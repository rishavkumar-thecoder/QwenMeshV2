"""Check what MCP tools are available in agent B."""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

import asyncio
from qwenmesh.qwen_agent import ensure_bridge

async def main():
    print("Checking MCP bridge status for agent B (port 9223)...")
    info = await ensure_bridge(9223, "B", reload_on_change=False)
    print(f"Bridge info: {info}")
    
    if info.get("tools"):
        print(f"\n=== AVAILABLE TOOLS ({len(info['tools'])}) ===")
        for tool in info["tools"]:
            name = tool.get("name", "?")
            desc = tool.get("description", "")[:80]
            print(f"  - {name}: {desc}")
    else:
        print("\nNo tools found in bridge info!")
        print("Full info:")
        import json
        print(json.dumps(info, indent=2, default=str))

asyncio.run(main())
