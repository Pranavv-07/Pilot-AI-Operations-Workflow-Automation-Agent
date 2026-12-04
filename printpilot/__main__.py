import argparse
import uvicorn


def main():
    parser = argparse.ArgumentParser(prog="PrintPilot AI")
    parser.add_argument("service",nargs="?",choices=("web","telegram"),default="web")
    parser.add_argument("--port",type=int,default=8000)
    args = parser.parse_args()
    if args.service == "telegram":
        from .bot import main as bot
        bot()
    else:
        from .web import app
        # The webhook verification uses a secret query parameter.
        uvicorn.run(app,host="127.0.0.1",port=args.port,access_log=not app.state.settings.providers["whatsapp"])


if __name__ == "__main__":
    main()
