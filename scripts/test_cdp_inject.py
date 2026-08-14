"""Manual test: inject prompt into Agent B and extract response."""
import sys, asyncio
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.qwen_agent import inject_prompt, wait_for_answer, extract_last_response, get_agent

async def test_agent_b():
    spec = get_agent("B")
    port = spec.port
    print(f"Testing Agent B (port {port})...")
    
    # Step 1: Inject prompt
    print("\n[1/3] Injecting prompt: 'Say hello in exactly 3 words'")
    try:
        result = await inject_prompt(port, "Say hello in exactly 3 words")
        print(f"     Inject result: {result}")
    except Exception as e:
        print(f"     [ERROR] Injection failed: {type(e).__name__}: {e}")
        return
    
    # Step 2: Wait for answer
    print("\n[2/3] Waiting for Qwen to generate answer (timeout=60s)...")
    try:
        answer = await wait_for_answer(port, timeout_s=60, poll_s=2.0)
        print(f"     Answer received: {answer}")
    except Exception as e:
        print(f"     [ERROR] Wait failed: {type(e).__name__}: {e}")
        return
    
    # Step 3: Extract last response
    print("\n[3/3] Extracting last response from DOM...")
    try:
        response = await extract_last_response(port)
        print(f"     Response: {response}")
    except Exception as e:
        print(f"     [ERROR] Extraction failed: {type(e).__name__}: {e}")
        return
    
    print("\n[OK] Test complete!")

if __name__ == "__main__":
    asyncio.run(test_agent_b())
