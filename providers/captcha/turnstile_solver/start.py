"""启动本地 Turnstile Solver 服务"""
from .api_solver import create_app, parse_args


def main():
    args = parse_args()
    app = create_app(
        headless=not args.no_headless,
        useragent=args.useragent,
        debug=args.debug,
        browser_type=args.browser_type,
        thread=args.thread,
        proxy_support=args.proxy,
        use_random_config=args.random,
        browser_name=args.browser,
        browser_version=args.version,
    )
    app.run(host=args.host, port=int(args.port), use_reloader=False)


if __name__ == "__main__":
    main()
