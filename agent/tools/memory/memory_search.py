"""
Memory search tool

Allows agents to search their memory using semantic and keyword search
"""

from typing import Dict, Any, Optional
from agent.tools.base_tool import BaseTool


class MemorySearchTool(BaseTool):
    """Tool for searching agent memory"""
    
    name: str = "memory_search"
    description: str = (
        "Search agent's long-term memory using semantic and keyword search. "
        "Use this to recall past conversations, preferences, and knowledge."
    )
    params: dict = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query (can be natural language question or keywords)"
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (default: 10)",
                "default": 10
            },
            "min_score": {
                "type": "number",
                "description": "Minimum relevance score (0-1, default: 0.1)",
                "default": 0.1
            }
        },
        "required": ["query"]
    }
    
    def __init__(self, memory_manager, user_id: Optional[str] = None):
        """
        Initialize memory search tool
        
        Args:
            memory_manager: MemoryManager instance
            user_id: Optional user ID for scoped search
        """
        super().__init__()
        self.memory_manager = memory_manager
        self.user_id = user_id

        from config import conf
        if conf().get("knowledge", True):
            self.description = (
                "Search agent's long-term memory, knowledge base, bi-temporal entity/relation graph, "
                "and audio ideas using semantic and keyword search. Use this to recall past conversations, "
                "project owners, blockers, commitments, preferences, and knowledge pages."
            )

    def _search_graph_section(self, query: str, max_results: int) -> list:
        """Query local bi-temporal entity graph and audio ideas (GraphRAG augmentation)."""
        try:
            from pathlib import Path
            from agent.memory.dream_pipeline import get_graph_store

            ws_raw = None
            if getattr(self.memory_manager, "config", None) is not None:
                ws_raw = self.memory_manager.config.get_workspace()
            ws = Path(ws_raw) if ws_raw else None
            ctx = get_graph_store(ws).search_graph_context(query, limit=min(6, max(3, int(max_results or 6))))
        except Exception:
            return []

        entities = ctx.get("entities") or []
        facts = ctx.get("facts") or []
        ideas = ctx.get("audio_ideas") or []
        if not entities and not facts and not ideas:
            return []

        lines = ["\n[Entity Graph & Bi-temporal Facts]"]
        for f in facts:
            state = "historical" if f.get("invalid_at") else "active"
            src = f.get("src_name") or ""
            dst = f.get("dst_name") or ""
            rel = f.get("relation_type") or "related_to"
            fact_text = f.get("fact") or f.get("evidence_excerpt") or ""
            url = f.get("evidence_url") or ""
            line = f"- ({state}) {src} --[{rel}]--> {dst}: {fact_text}"
            if url:
                line += f" (source: {url})"
            lines.append(line)
        if not facts and entities:
            for e in entities[:4]:
                aliases = f" ({', '.join(e.get('aliases') or [])})" if e.get("aliases") else ""
                lines.append(f"- [{e.get('category')}] {e.get('name')}{aliases}: {e.get('summary') or ''}")
        if ideas:
            lines.append("\n[Audio Ideas]")
            for idea in ideas:
                proj = f" [{idea.get('matched_project_name')}]" if idea.get("matched_project_name") else ""
                lines.append(
                    f"- {idea.get('title')}{proj} ({idea.get('tone_tag') or 'neutral'}): "
                    f"{idea.get('idea_summary') or ''}"
                )
        return lines
    
    def execute(self, args: dict):
        """
        Execute memory search
        
        Args:
            args: Dictionary with query, max_results, min_score
            
        Returns:
            ToolResult with formatted search results
        """
        from agent.tools.base_tool import ToolResult
        import asyncio
        
        query = args.get("query")
        max_results = args.get("max_results", 10)
        min_score = args.get("min_score", 0.1)
        
        if not query:
            return ToolResult.fail("Error: query parameter is required")
        
        try:
            # Run async search in sync context
            results = asyncio.run(self.memory_manager.search(
                query=query,
                user_id=self.user_id,
                max_results=max_results,
                min_score=min_score,
                include_shared=True
            ))
            graph_lines = self._search_graph_section(query, max_results)
            
            if not results and not graph_lines:
                # Return clear message that no memories exist yet
                # This prevents infinite retry loops
                return ToolResult.success(
                    f"No memories found for '{query}'. "
                    f"This is normal if no memories have been stored yet. "
                    f"You can store new memories by writing to MEMORY.md or memory/YYYY-MM-DD.md files."
                )
            
            # Format results
            output = []
            if results:
                output.append(f"Found {len(results)} relevant memories:\n")

                # The knowledge section of the prompt names this root too, but it is
                # skipped entirely when there is no index.md, and these paths are
                # useless to a reader who does not know what they are relative to.
                hint = self._knowledge_root_hint(results)
                if hint:
                    output.append(hint)
                
                for i, result in enumerate(results, 1):
                    output.append(f"\n{i}. {result.path} (lines {result.start_line}-{result.end_line})")
                    output.append(f"   Score: {result.score:.3f}")
                    output.append(f"   Snippet: {result.snippet}")
            if graph_lines:
                output.extend(graph_lines)
            
            return ToolResult.success("\n".join(output))
            
        except Exception as e:
            return ToolResult.fail(f"Error searching memory: {str(e)}")

    def _knowledge_root_hint(self, results) -> Optional[str]:
        """Where the "knowledge/..." paths below actually live, when that is not
        under the workspace every other tool resolves against.

        An Agent with no knowledge/ of its own reads the shared copy, so these
        paths are relative to the shared root. Said once for the whole result
        set rather than per hit, and only when the two roots differ, so the
        common single-Agent install sees nothing new.
        """
        if not any(str(r.path).startswith("knowledge/") for r in results):
            return None
        try:
            import os
            from common import state_dir

            workspace = str(self.memory_manager.config.get_workspace())
            root = str(state_dir.knowledge_dir(base=workspace))
            own = os.path.join(workspace, "knowledge")
            if os.path.realpath(root) == os.path.realpath(own):
                return None
            return f'("knowledge/..." below is relative to {root})\n'
        except Exception:
            return None
