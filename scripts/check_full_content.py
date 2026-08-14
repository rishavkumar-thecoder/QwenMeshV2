"""Diagnostic: Get full page content and look for MESH_RESULT blocks."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from qwenmesh.qwen_agent import CdpClient

GET_FULL_CONTENT_JS = """
(() => {
  // Get all text content from the page
  const body = document.body.innerText || '';
  
  // Look for MESH_RESULT blocks
  const meshMatches = body.match(/```MESH_RESULT[\\s\\S]*?```/g) || [];
  
  // Look for any JSON blocks with mesh_result
  const jsonBlocks = [];
  const jsonRegex = /\\{[\\s\\S]*?"mesh_result"[\\s\\S]*?\\}/g;
  let match;
  while ((match = jsonRegex.exec(body)) !== null) {
    jsonBlocks.push(match[0]);
  }
  
  // Get the last 2000 chars of the page (where responses usually are)
  const lastChars = body.slice(-2000);
  
  return JSON.stringify({
    totalLength: body.length,
    meshResultBlocks: meshMatches.length,
    jsonBlocksFound: jsonBlocks.length,
    lastChars: lastChars,
    meshResults: meshMatches.slice(0, 3), // First 3 matches
    jsonSamples: jsonBlocks.slice(0, 3) // First 3 matches
  });
})()
"""

async def check_agent(agent_id, port):
    print(f"\n{'='*60}")
    print(f"Agent {agent_id} (port {port})")
    print(f"{'='*60}")
    
    cdp = CdpClient(port)
    try:
        await cdp.attach_chat()
        result = await cdp.evaluate(GET_FULL_CONTENT_JS)
        data = result
        
        if isinstance(data, str):
            import json
            data = json.loads(data)
        
        print(f"Total page length: {data['totalLength']} chars")
        print(f"MESH_RESULT blocks found: {data['meshResultBlocks']}")
        print(f"JSON blocks with mesh_result: {data['jsonBlocksFound']}")
        
        print(f"\n--- Last 2000 chars of page ---")
        print(data['lastChars'])
        
        if data['meshResultBlocks'] > 0:
            print(f"\n--- MESH_RESULT blocks found ---")
            for i, block in enumerate(data['meshResults'], 1):
                print(f"\nBlock {i}:")
                print(block)
        
        if data['jsonBlocksFound'] > 0:
            print(f"\n--- JSON blocks with mesh_result ---")
            for i, block in enumerate(data['jsonSamples'], 1):
                print(f"\nBlock {i}:")
                print(block[:500])
                
    except Exception as exc:
        print(f"[ERROR] {exc}")
    finally:
        await cdp.close()

async def main():
    await check_agent("B", 9223)
    await check_agent("D", 9225)

if __name__ == "__main__":
    asyncio.run(main())
