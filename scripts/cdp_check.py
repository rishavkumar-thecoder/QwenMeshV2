"""Quick CDP health check for the 3 running agents."""
import urllib.request, json

ports = {"B (worker)": 9223, "C (leader)": 9224, "D (worker)": 9225}
for name, port in ports.items():
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=3) as r:
            data = json.loads(r.read())
            print(f"  {name:15s} port {port} OK  browser={data.get('Browser','?')}")
    except Exception as e:
        print(f"  {name:15s} port {port} DOWN  ({type(e).__name__})")
