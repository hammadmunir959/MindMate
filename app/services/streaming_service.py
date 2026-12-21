import json
import logging
from typing import Any, AsyncGenerator

from app.agents.output_guard import guard_clinician_output

logger = logging.getLogger(__name__)


class StreamingService:
    @staticmethod
    async def stream_events(graph: Any, state: dict, config: dict = None) -> AsyncGenerator[str, None]:
        """Buffer the clinician reply, run the output guard (S6), then emit SSE."""
        buffer: list[str] = []
        try:
            async for event in graph.astream_events(state, config=config, version="v2"):
                node_name = event.get("metadata", {}).get("langgraph_node")

                if event["event"] == "on_chat_model_stream" and node_name == "call_llm":
                    chunk = event["data"].get("chunk")
                    content = getattr(chunk, "content", "")
                    if content:
                        buffer.append(content)

            if buffer:
                full_text = "".join(buffer)
                safe_text, flagged = guard_clinician_output(full_text)
                if flagged:
                    logger.warning("Output guard replaced unsafe clinician reply.")
                yield f"data: {json.dumps({'content': safe_text})}\n\n"

        except Exception as e:
            logger.error("Streaming error: %s", type(e).__name__)
            yield f"data: {json.dumps({'error': 'An internal error occurred while generating the response.'})}\n\n"
        finally:
            yield "data: [DONE]\n\n"
