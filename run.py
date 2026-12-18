import uvicorn
from app.config import APP_ENV, HOST, PORT

if __name__ == "__main__":
    print("=" * 70)
    print("  Smart College Entry & Exit Management System")
    print(f"  Server Environment: {APP_ENV}")
    print("=" * 70)
    print(f"Access URL: http://{HOST}:{PORT}")
    if APP_ENV != "production":
        print("Default Admin Credentials: admin / Admin@123")
    print("=" * 70)
    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=False,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
