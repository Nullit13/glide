import sys

if sys.version_info < (3, 11):
    sys.stderr.write("Glide needs Python 3.11 or newer.\n")
    raise SystemExit(1)

from glide import workers

if __name__ == "__main__":
    if sys.argv[1:2] == [workers.FLAG]:
        raise SystemExit(workers.run(sys.argv[2:]))
    from glide.app import main

    raise SystemExit(main())
