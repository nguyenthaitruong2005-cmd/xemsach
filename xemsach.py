"""Điểm vào cho PyInstaller (import tuyệt đối). Khi phát triển: python -m app"""
from app.main import main

if __name__ == "__main__":
    raise SystemExit(main())
