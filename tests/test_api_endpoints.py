import requests
import json
import sys
import io



def run_tests():
    base_url = "http://127.0.0.1:8000/api"
    print("=" * 60)
    print("API Endpoints Integration Testing")
    print("=" * 60)

    # Test 1: 共享内存并发诊断接口
    print("测试 1: GET /system/shm-diagnostics ...")
    try:
        r = requests.get(f"{base_url}/system/shm-diagnostics", timeout=5)
        print(f"   -> 状态码: {r.status_code}")
        data = r.json()
        print(f"   -> 响应数据: {json.dumps(data, ensure_ascii=False)}")
        if r.status_code == 200:
            print("   -> [SUCCESS]")
        else:
            print("   -> [FAILED]")
    except Exception as e:
        print(f"   -> [ERROR]: {e}")
    print("-" * 50)

    # Test 2: 3D IoU 计算接口
    print("测试 2: POST /lidar/calculate-3d-iou ...")
    payload = {
        "box1": {
            "pos": {"x": 1.0, "y": 2.0, "z": 0.0},
            "size": {"w": 1.5, "h": 2.0, "d": 4.0},
            "yaw": 0.0
        },
        "box2": {
            "pos": {"x": 1.2, "y": 2.1, "z": 0.0},
            "size": {"w": 1.5, "h": 2.0, "d": 4.0},
            "yaw": 0.0
        }
    }
    try:
        r = requests.post(f"{base_url}/lidar/calculate-3d-iou", json=payload, timeout=5)
        print(f"   -> 状态码: {r.status_code}")
        data = r.json()
        print(f"   -> 响应数据: {json.dumps(data, ensure_ascii=False)}")
        if r.status_code == 200 and "iou" in data:
            print("   -> [SUCCESS]")
        else:
            print("   -> [FAILED]")
    except Exception as e:
        print(f"   -> [ERROR]: {e}")
    print("-" * 50)

    # Test 3: 卡尔曼时序外推接口
    print("测试 3: POST /lidar/extrapolate-ctrv ...")
    payload = {
        "pos": {"x": 0.0, "y": 0.0, "z": 0.0},
        "size": {"w": 1.8, "h": 1.6, "d": 4.0},
        "yaw": 0.0,
        "steps": 3,
        "v_long": 1.0,
        "v_lat": 0.0,
        "model_type": "ca",
        "q_noise": 0.05,
        "r_noise": 0.2
    }
    try:
        r = requests.post(f"{base_url}/lidar/extrapolate-ctrv", json=payload, timeout=5)
        print(f"   -> 状态码: {r.status_code}")
        data = r.json()
        print(f"   -> 响应数据: {json.dumps(data, ensure_ascii=False)}")
        if r.status_code == 200 and "results" in data:
            print("   -> [SUCCESS]")
        else:
            print("   -> [FAILED]")
    except Exception as e:
        print(f"   -> [ERROR]: {e}")
    print("=" * 60)
    print("API Testing Completed!")
    print("=" * 60)

if __name__ == "__main__":
    if sys.platform == "win32":
        try:
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")
        except Exception:
            pass
    run_tests()
