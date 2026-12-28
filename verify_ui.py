"""Verify the Vite dev server serves HTML, JS modules, and compiled Tailwind CSS."""
import urllib.request

BASE = "http://127.0.0.1:5173"


def get(path):
    req = urllib.request.Request(BASE + path)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read().decode()


# 1. HTML shell
status, html = get("/")
print("HTML:", status, "| len:", len(html), "| root div:", 'id="root"' in html)

# 2. Compiled Tailwind CSS
status, css = get("/src/index.css")
print("CSS:", status, "| len:", len(css))
print("  raw @tailwind left:", "@tailwind" in css)
for cls in [".bg-white", ".shadow-md", ".rounded-lg", ".text-3xl", ".bg-slate-50", ".mx-auto"]:
    print(f"  compiled utility {cls}:", cls in css)
print("  CSS head:", css[:200].replace("\n", " "))

# 3. JS entry module
status, js = get("/src/main.tsx")
print("main.tsx:", status, "| len:", len(js))

# 4. App module
status, appjs = get("/src/App.tsx")
print("App.tsx:", status, "| len:", len(appjs), "| has RegulaFlow UI:", "RegulaFlow UI" in appjs)

# 5. Backend proxy check (via Vite /api proxy -> FastAPI on 8000)
try:
    status, health = get("/api/v1/health")
    print("API proxy /api/v1/health:", status, health[:120])
except Exception as e:
    print("API proxy /api/v1/health: ERROR -", e)
