"""Tiện ích tạo JWT hợp lệ / hết hạn / sai chữ ký phục vụ kiểm thử curl."""

import argparse
from datetime import datetime, timedelta, timezone
import os
import jwt


def generate_token(sub: str, secret: str, expires_in_seconds: int = 3600) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in_seconds),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def main():
    parser = argparse.ArgumentParser(description="Generate JWT for curl testing")
    parser.add_argument("--sub", default="student-01")
    parser.add_argument("--secret", default=os.environ.get("JWT_SECRET", "dev-demo-secret-32-bytes-minimum!!"))
    parser.add_argument("--expired", action="store_true", help="Tạo token đã hết hạn")
    parser.add_argument("--wrong-secret", action="store_true", help="Ký bằng secret sai")
    args = parser.parse_args()

    secret = "wrong-secret-key-for-negative-test!!" if args.wrong_secret else args.secret
    ttl = -60 if args.expired else 3600
    print(generate_token(args.sub, secret, ttl))


if __name__ == "__main__":
    main()
