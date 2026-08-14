"""Diagnostic: Check what Qwen B and D are currently showing in their chats."""
import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from qwenmesh.qwen_agent import extract_last_response

async def main():
    for agent_id, port in [("B", 9223), ("D", 9225)]:
        print(f"\n{'='*60}")
        print(f"Agent {agent_id} (port {port})")
        print(f"{'='*60}")
        
        try:
            info = await extract_last_response(port)
            if info.get("found"):
                text = info.get("text", "")
                print(f"[OK] Found response bubble")
                print(f"   Length: {len(text)} chars")
                print(f"   Generating: {info.get('isGenerating')}")
                print(f"   Bubble count: {info.get('bubbleCount')}")
                print(f"\n   Content (first 1000 chars):")
                print(f"   {text[:1000]}")
                if len(text) > 1000:
                    print(f"\n   ... ({len(text) - 1000} more chars)")
            else:
                print(f"[ERROR] No response bubble found")
                print(f"   Raw info: {info}")
        except Exception as exc:
            print(f"[ERROR] {exc}")

if __name__ == "__main__":
    asyncio.run(main())
