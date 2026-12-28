import urllib.request
import re

try:
    req = urllib.request.Request('http://localhost:5173/')
    with urllib.request.urlopen(req) as response:
        body = response.read().decode()
        tailwind_classes = ['max-w', 'px-', 'py-', 'bg-', 'text-', 'container']
        found = [c for c in tailwind_classes if c in body]
        print('Tailwind-related classes found:', found)
        classes = re.findall(r'class="([^"]+)"', body)
        if classes:
            print('Sample class attributes:', classes[:5])
        else:
            print('No class attributes found in HTML')
except Exception as e:
    print('Error:', e)