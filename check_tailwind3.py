import urllib.request

try:
    req = urllib.request.Request('http://localhost:5173/')
    with urllib.request.urlopen(req) as response:
        body = response.read().decode()
        # Print last part of body
        print('--- Last 500 chars:', body[-500:])
        # Check for any class attributes anywhere
        import re
        all_classes = re.findall(r'class="([^"]*)"', body)
        if all_classes:
            print('All class attributes found:', all_classes[:10])
        else:
            print('No class attributes found anywhere in HTML')
except Exception as e:
    print('Error:', e)