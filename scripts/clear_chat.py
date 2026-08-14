"""Clear chat history and start fresh conversations for B and D."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from qwenmesh.qwen_agent import CdpClient

NEW_CHAT_JS = """
(() => {
  // Look for "New Chat" button
  const buttons = [...document.querySelectorAll('button, [role=button]')];
  const getText = el => (el.getAttribute('aria-label') || el.innerText || el.title || '').trim();
  
  // Find new chat button
  const newChatBtn = buttons.find(el => 
    /new chat|new conversation|clear|start over/i.test(getText(el))
  );
  
  if (newChatBtn) {
    newChatBtn.click();
    return 'CLICKED: ' + getText(newChatBtn);
  }
  
  // Try looking for a plus icon or similar
  const plusBtn = buttons.find(el => 
    getText(el).includes('+') || getText(el).includes('new')
  );
  
  if (plusBtn) {
    plusBtn.click();
    return 'CLICKED_PLUS: ' + getText(plusBtn);
  }
  
  return 'NO_BUTTON_FOUND';
})()
"""

async def clear_chat(agent_id, port):
    print(f"\n{'='*60}")
    print(f"Clearing chat for Agent {agent_id} (port {port})")
    print(f"{'='*60}")
    
    cdp = CdpClient(port)
    try:
        await cdp.attach_chat()
        result = await cdp.evaluate(NEW_CHAT_JS)
        print(f"Result: {result}")
        
        # Wait a moment for the new chat to load
        await asyncio.sleep(2)
        print("[OK] Chat cleared and new conversation started")
        
    except Exception as exc:
        print(f"[ERROR] {exc}")
    finally:
        await cdp.close()

async def main():
    await clear_chat("B", 9223)
    await clear_chat("D", 9225)
    
    print("\n" + "="*60)
    print("Ready to run V7 pilot with fresh conversations!")
    print("="*60)

if __name__ == "__main__":
    asyncio.run(main())
