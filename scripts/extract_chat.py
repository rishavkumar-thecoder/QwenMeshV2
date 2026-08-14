"""Extract chat history from a Qwen agent via CDP (improved version)."""
import asyncio
import json
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.qwen_agent import CdpClient

EXTRACT_CHAT_JS = """
(() => {
  // Try multiple selectors to find chat messages
  const selectors = [
    '[class*="chat-message"]',
    '[class*="message"]',
    '[data-message-id]',
    '.chat-bubble'
  ];
  
  let bubbles = [];
  for (const sel of selectors) {
    const found = [...document.querySelectorAll(sel)];
    if (found.length > bubbles.length) {
      bubbles = found;
    }
  }
  
  const messages = bubbles.map(b => {
    const role = b.classList.contains('chat-message--user') ? 'USER' : 
                 b.classList.contains('chat-message--assistant') ? 'ASSISTANT' : 
                 b.querySelector('[class*="avatar"]') ? 'ASSISTANT' : 'UNKNOWN';
    const content = b.querySelector('[class*="markdown"]')?.innerText || 
                    b.querySelector('[class*="content"]')?.innerText || 
                    b.innerText;
    return { role, content: content.substring(0, 800) };
  });
  return JSON.stringify(messages.slice(-10));
})()
"""

async def main(port):
    cdp = CdpClient(port, timeout=15.0)
    try:
        await cdp.attach_chat()
        raw = await cdp.evaluate(EXTRACT_CHAT_JS)
        messages = json.loads(raw) if raw else []
        print(f"\n=== CHAT HISTORY (port {port}) ===")
        for i, msg in enumerate(messages):
            print(f"\n[{i}] {msg['role']}:")
            print(msg['content'])
            print("-" * 60)
    finally:
        await cdp.close()

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9223
    asyncio.run(main(port))
