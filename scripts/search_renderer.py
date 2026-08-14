"""Search the renderer JS bundle for model/auth related strings."""
import re, sys

js_path = r'C:\Users\RAJEEV KUMAR\qwen-src\out\renderer\assets\index-J-5aykDP.js'

with open(js_path, 'rb') as f:
    data = f.read().decode('utf-8', 'ignore')

print(f"=== Renderer bundle: {len(data):,} chars ===\n")

# 1. Find model identifiers
print("[1] Model identifiers:")
model_patterns = [
    r'"(qwen[^"]*max[^"]*)"',
    r'"(qwen[^"]*plus[^"]*)"',
    r'"(qwen[^"]*turbo[^"]*)"',
    r'"(qwen3[^"]*)"',
    r'"(qwq[^"]*)"',
    r'"(model[_-][^"]{3,30})"',
]
for pat in model_patterns:
    matches = re.findall(pat, data, re.IGNORECASE)
    for m in sorted(set(matches))[:10]:
        print(f"    {m}")

# 2. Find localStorage keys
print("\n[2] localStorage/sessionStorage keys:")
ls_patterns = [
    r'localStorage\.(?:set|get|remove)Item\(["\']([^"\']+)["\']',
    r'sessionStorage\.(?:set|get|remove)Item\(["\']([^"\']+)["\']',
]
for pat in ls_patterns:
    matches = re.findall(pat, data)
    for m in sorted(set(matches))[:30]:
        print(f"    {m}")

# 3. Find API endpoints
print("\n[3] API endpoints:")
api_patterns = [
    r'["\'](/api/[^"\']{3,50})["\']',
    r'fetch\(["\']([^"\']+)["\']',
]
for pat in api_patterns:
    matches = re.findall(pat, data)
    for m in sorted(set(matches))[:20]:
        print(f"    {m}")

# 4. Find auth-related strings
print("\n[4] Auth/account strings:")
auth_patterns = [
    r'["\'](authorization|bearer|access[_-]?token|refresh[_-]?token)["\']',
    r'["\'](/auth/[^"\']+)["\']',
    r'["\'](/user/[^"\']+)["\']',
]
for pat in auth_patterns:
    matches = re.findall(pat, data, re.IGNORECASE)
    for m in sorted(set(matches))[:20]:
        print(f"    {m}")

# 5. Find model selection related code
print("\n[5] Model selection context (50 chars around 'model'):")
contexts = re.finditer(r'.{0,40}model.{0,40}', data, re.IGNORECASE)
seen = set()
count = 0
for m in contexts:
    ctx = m.group(0).replace('\n', ' ').strip()
    if ctx not in seen and len(ctx) > 10:
        seen.add(ctx)
        print(f"    ...{ctx}...")
        count += 1
        if count >= 20:
            break
