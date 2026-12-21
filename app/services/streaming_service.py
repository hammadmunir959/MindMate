import json
import logging
from typing import AsyncGenerator, Any

logger = logging.getLogger(__name__)

class StreamingService:
    @staticmethod
    async def stream_events(graph: Any, state: dict, config: dict = None) -> AsyncGenerator[str, None]:
        """
        Streams only the clinician response tokens as Server-Sent Events (SSE).
        Filters out internal agent reasoning (supervisor, extractor, etc.).
        """
        try:
            async for event in graph.astream_events(state, config=config, version="v2"):
                # Metadata check is the standard way in LangGraph to identify node origin.
                # We only want tokens from the 'call_llm' node which represents the clinician persona.
                node_name = event.get("metadata", {}).get("langgraph_node")
                
                if event["event"] == "on_chat_model_stream" and node_name == "call_llm":
                    chunk = event["data"].get("chunk")
                    content = getattr(chunk, "content", "")
                    if content:
                        yield f"data: {json.dumps({'content': content})}\n\n"
                        
        except Exception as e:
            logger.error("Streaming error: %s", type(e).__name__)
            yield f"data: {json.dumps({'error': 'An internal error occurred while generating the response.'})}\n\n"
        finally:
            yield "data: [DONE]\n\n"
