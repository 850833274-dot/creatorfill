import sys

if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        from creator_fill.selftest import run
        raise SystemExit(run(sys.argv[2]))
    from creator_fill.gui import main
    raise SystemExit(main())
