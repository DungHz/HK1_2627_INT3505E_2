"""Sinh traffic hỗn hợp (2xx, 4xx, 5xx, slow) để Prometheus scrape và lấp đầy 4 panel RED."""

import argparse
import random
import time
import requests


def run_traffic(base_url: str, duration_seconds: int, include_slow_spike: bool) -> None:
    end = time.time() + duration_seconds
    sent = 0
    print(f"[load] Sending traffic to {base_url} for {duration_seconds}s ...")
    while time.time() < end:
        r = random.random()
        try:
            if r < 0.55:
                requests.get(f"{base_url}/api/products?jitter=1", timeout=5)
            elif r < 0.80:
                requests.post(f"{base_url}/api/orders", json={"product_id": random.choice([1, 2, 3]), "qty": 1}, timeout=5)
            elif r < 0.88:
                requests.post(f"{base_url}/api/orders", json={}, timeout=5)  # 400
            elif r < 0.94:
                requests.get(f"{base_url}/api/error", timeout=5)  # 500
            elif include_slow_spike:
                requests.get(f"{base_url}/api/slow?seconds=0.75", timeout=5)  # kích hoạt p95 > 0.5s
            else:
                requests.get(f"{base_url}/api/products", timeout=5)
            sent += 1
        except requests.RequestException as exc:
            print(f"[load] warning: {exc}")
        time.sleep(0.15)
    print(f"[load] Done! Total requests sent: {sent}")


def main():
    parser = argparse.ArgumentParser(description="Generate RED metrics traffic for BTVN 3")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--duration", type=int, default=90, help="Thời gian chạy (giây)")
    parser.add_argument("--no-slow", action="store_true", help="Không tạo spike latency > 0.5s")
    args = parser.parse_args()
    run_traffic(args.url, args.duration, include_slow_spike=not args.no_slow)


if __name__ == "__main__":
    main()
