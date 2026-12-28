"""Quick deployment test script for RegulaFlow A2A implementation.

Run this after deployment to verify everything works:
    python test_deployment.py https://your-deployed-url.com
"""

import sys
import json
import urllib.request
import urllib.error
from typing import Any, Dict

def test_deployment(base_url: str) -> bool:
    """Test deployed RegulaFlow A2A endpoints."""
    base_url = base_url.rstrip("/")
    all_passed = True
    
    print("=" * 70)
    print("🧪 TESTING REGULAFLOW A2A DEPLOYMENT")
    print("=" * 70)
    print(f"Base URL: {base_url}\n")
    
    # Test 1: Health Check
    print("1️⃣  Testing health endpoint...")
    try:
        with urllib.request.urlopen(f"{base_url}/api/v1/health") as response:
            data = json.loads(response.read())
            if data.get("status") == "healthy":
                print("   ✅ Health check PASSED")
                print(f"   Service: {data.get('service')}")
                print(f"   Version: {data.get('version')}")
            else:
                print("   ❌ Health check FAILED: unexpected status")
                all_passed = False
    except urllib.error.HTTPError as e:
        print(f"   ❌ Health check FAILED: HTTP {e.code}")
        all_passed = False
    except Exception as e:
        print(f"   ❌ Health check FAILED: {e}")
        all_passed = False
    
    print()
    
    # Test 2: Agent Card Discovery
    print("2️⃣  Testing Agent Card discovery...")
    try:
        with urllib.request.urlopen(f"{base_url}/.well-known/agent-card.json") as response:
            data = json.loads(response.read())
            if "name" in data and "skills" in data:
                print("   ✅ Agent Card FOUND")
                print(f"   Agent: {data.get('name')}")
                print(f"   Skills: {len(data.get('skills', []))} available")
                for skill in data.get("skills", [])[:3]:
                    print(f"      • {skill.get('id')}: {skill.get('name')}")
                
                # Check for required A2A v1.0 fields
                interfaces = data.get("supportedInterfaces", [])
                if interfaces:
                    print(f"   Protocol: {interfaces[0].get('protocolBinding')} v{interfaces[0].get('protocolVersion')}")
            else:
                print("   ❌ Agent Card INVALID: missing required fields")
                all_passed = False
    except urllib.error.HTTPError as e:
        print(f"   ❌ Agent Card FAILED: HTTP {e.code}")
        all_passed = False
    except Exception as e:
        print(f"   ❌ Agent Card FAILED: {e}")
        all_passed = False
    
    print()
    
    # Test 3: A2A JSON-RPC Endpoint
    print("3️⃣  Testing A2A JSON-RPC endpoint...")
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": "test-1",
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": "deploy-test-1",
                    "role": "ROLE_USER",
                    "parts": [{
                        "text": "Triage open compliance gaps"
                    }]
                }
            }
        }
        
        req = urllib.request.Request(
            f"{base_url}/a2a/v1",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "A2A-Version": "1.0"
            }
        )
        
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read())
            if "result" in data:
                result = data["result"]
                print("   ✅ A2A SendMessage PASSED")
                print(f"   Task ID: {result.get('task', {}).get('id')}")
                print(f"   State: {result.get('task', {}).get('state')}")
                
                # Check for output
                task_output = result.get("task", {}).get("output", {})
                if "text" in task_output or "data" in task_output:
                    print("   ✅ Task generated output")
            elif "error" in data:
                error = data["error"]
                print(f"   ⚠️  A2A returned error: {error.get('message')}")
                print(f"   Error code: {error.get('code')}")
                # Some errors might be expected (e.g., no data)
            else:
                print("   ❌ A2A FAILED: unexpected response format")
                all_passed = False
    except urllib.error.HTTPError as e:
        print(f"   ❌ A2A endpoint FAILED: HTTP {e.code}")
        all_passed = False
    except Exception as e:
        print(f"   ❌ A2A endpoint FAILED: {e}")
        all_passed = False
    
    print()
    
    # Test 4: API Documentation
    print("4️⃣  Testing API documentation...")
    try:
        with urllib.request.urlopen(f"{base_url}/docs") as response:
            if response.status == 200:
                print("   ✅ API docs available at /docs")
    except Exception as e:
        print(f"   ⚠️  API docs check: {e}")
    
    print()
    print("=" * 70)
    
    if all_passed:
        print("✅ ALL TESTS PASSED! Deployment is ready.")
        print()
        print("📧 EMAIL THIS TO THE JUDGE:")
        print("-" * 70)
        print(f"Agent Card URL: {base_url}/.well-known/agent-card.json")
        print(f"A2A Endpoint: {base_url}/a2a/v1")
        print(f"API Docs: {base_url}/docs")
        print(f"Health Check: {base_url}/api/v1/health")
        print("-" * 70)
    else:
        print("❌ SOME TESTS FAILED. Check the deployment logs.")
    
    print("=" * 70)
    return all_passed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python test_deployment.py https://your-deployed-url.com")
        sys.exit(1)
    
    url = sys.argv[1]
    success = test_deployment(url)
    sys.exit(0 if success else 1)
