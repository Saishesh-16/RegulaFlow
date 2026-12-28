import urllib.request

try:
    req = urllib.request.Request('http://localhost:5173/')
    with urllib.request.urlopen(req) as response:
        body = response.read().decode()
        # Check for Tailwind CSS link
        if 'index.css' in body:
            print('CSS file referenced in HTML')
        # Check for tailwind
        if '@tailwind' in body:
            print('Tailwind directives in HTML')
        # Look for any style tags or links
        link_start = body.find('<link')
        while link_start > 0:
            link_end = body.find('>', link_start) + 1
            link = body[link_start:link_end]
            if 'href' in link and 'css' in link:
                print('CSS link:', link[:100])
            link_start = body.find('<link', link_end)
        
        # Check style tags
        style_start = body.find('<style')
        if style_start > 0:
            style_end = body.find('</style>', style_start)
            if style_end > 0:
                print('Style tag content (first 200 chars):', body[style_start:style_end+8][:200])
        
        print('--- Body length:', len(body))
        print('--- First 500 chars:', body[:500])
except Exception as e:
    print('Error:', e)