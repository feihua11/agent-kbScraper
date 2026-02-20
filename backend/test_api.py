"""
快速测试后端 API 是否正常
"""
import requests
import json

BASE_URL = "http://localhost:8000"

def test_root():
    """测试根路径"""
    try:
        response = requests.get(f"{BASE_URL}/")
        print(f"✓ 根路径测试: {response.status_code}")
        print(f"  响应: {response.json()}")
        return True
    except Exception as e:
        print(f"✗ 根路径测试失败: {e}")
        return False

def test_register():
    """测试注册"""
    try:
        data = {
            "username": "test_user",
            "password": "test123456",
            "dept": "测试部门"
        }
        response = requests.post(f"{BASE_URL}/api/auth/register", json=data)
        print(f"✓ 注册测试: {response.status_code}")
        if response.status_code == 200:
            print(f"  响应: {response.json()}")
        else:
            print(f"  错误: {response.text}")
        return response.status_code in [200, 400]  # 400可能是用户名已存在
    except Exception as e:
        print(f"✗ 注册测试失败: {e}")
        return False

def test_login():
    """测试登录"""
    try:
        data = {
            "username": "test_user",
            "password": "test123456"
        }
        response = requests.post(f"{BASE_URL}/api/auth/login", json=data)
        print(f"✓ 登录测试: {response.status_code}")
        if response.status_code == 200:
            result = response.json()
            print(f"  用户: {result.get('user', {}).get('username')}")
            print(f"  Token: {result.get('access_token', '')[:20]}...")
            return True
        else:
            print(f"  错误: {response.text}")
            return False
    except Exception as e:
        print(f"✗ 登录测试失败: {e}")
        return False

if __name__ == "__main__":
    print("=" * 50)
    print("后端 API 测试")
    print("=" * 50)
    
    if not test_root():
        print("\n❌ 后端服务可能未启动，请先启动后端服务")
        exit(1)
    
    print("\n" + "-" * 50)
    test_register()
    
    print("\n" + "-" * 50)
    test_login()
    
    print("\n" + "=" * 50)
    print("测试完成")

