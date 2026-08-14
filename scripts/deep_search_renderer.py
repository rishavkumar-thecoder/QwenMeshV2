"""Deep search renderer bundle for webview/chat.qwen/model context."""
import re

js_path = r'C:\Users\RAJEEV KUMAR\qwen-src\out\renderer\assets\index-J-5aykDP.js'
with open(js_path, 'rb') as f:
    data = f.read().decode('utf-8', 'ignore')

print(f"Bundle size: {len(data):,} chars\n")

# 1. chat.qwen.ai contexts
print("=== chat.qwen.ai contexts ===")
for m in re.finditer(r'.{0,80}chat\.qwen.{0,80}', data, re.IGNORECASE):
    ctx = m.group(0).replace('\n', ' ').strip()
    print(f"  {ctx[:200]}")

# 2. webview src / loadURL
print("\n=== webview src / loadURL ===")
for m in re.finditer(r'.{0,60}(webview.{0,20}src|loadURL|\.src\s*=).{0,60}', data, re.IGNORECASE):
    ctx = m.group(0).replace('\n', ' ').strip()
    print(f"  {ctx[:200]}")

# 3. Model strings in the bundle
print("\n=== Model strings ===")
for m in re.finditer(r'["\']([a-zA-Z0-9_-]*model[a-zA-Z0-9_-]*)["\']', data, re.IGNORECASE):
    print(f"  {m.group(1)[:100]}")

# 4. qwen-max, qwen-plus, qwen3
print("\n=== Specific model names ===")
for m in re.finditer(r'["\']([a-zA-Z0-9_-]*(?:qwen[-_]?(?:max|plus|turbo|3)|qwq)[a-zA-Z0-9_-]*)["\']', data, re.IGNORECASE):
    print(f"  {m.group(1)[:100]}")

# 5. localStorage keys
print("\n=== localStorage keys ===")
for m in re.finditer(r'localStorage\.\w+\(["\']([^"\']+)["\']', data):
    print(f"  {m.group(1)[:100]}")

# 6. API paths
print("\n=== API paths ===")
for m in re.finditer(r'["\'](/api/v\d+/[^"\']+)["\']', data):
    print(f"  {m.group(1)[:100]}")

# 7. Authorization/auth headers
print("\n=== Auth headers ===")
for m in re.finditer(r'["\'](Authorization|Bearer|X-[A-Za-z-]+)["\']', data, re.IGNORECASE):
    print(f"  {m.group(1)[:100]}")
