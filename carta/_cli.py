"""The ``carta-python`` command, which runs the functions in :obj:`carta.auth` from a shell."""

import argparse
import contextlib
import sys
import threading

from . import auth
from .util import CartaScriptingException


def _describe(login):
    parts = [login.url, f"stored in: {login.storage}"]
    if login.valid is True:
        parts.append(f"logged in as {login.username}" if login.username else "logged in")
    elif login.valid is False:
        parts.append("not accepted by the controller; log in again")
    else:
        parts.append("not checked")
    if login.expires is not None:
        parts.append(f"cookie expires {login.expires:%Y-%m-%d %H:%M}")
    return ", ".join(parts)


def _enter_pressed(event):
    """Set *event* when Enter is pressed in the terminal.

    The thread which waits for Enter cannot be stopped, so this is used only by the command, which ends afterwards.
    """

    def wait():
        with contextlib.suppress(EOFError, OSError):
            # At the end of the input, such as after Ctrl+D, readline returns an empty string; that is not Enter.
            if sys.stdin.readline():
                event.set()

    threading.Thread(target=wait, daemon=True).start()


def _login(args):
    if args.password:
        username = args.username or input("Username: ").strip()
        result = auth.login_with_password(args.url, username)
    else:
        terminal = sys.stdin.isatty()
        finished = threading.Event() if terminal else None

        def started():
            # Called just before Chrome opens, so that nothing is printed or read if the login cannot start.
            if terminal:
                message = (
                    "When you can see CARTA, press Enter here, or wait until Chrome closes (up to about half a "
                    "minute). After Enter, Chrome closes when it has saved the login, within a minute."
                )
                _enter_pressed(finished)
            else:
                message = "Chrome closes when the login is stored, up to about half a minute after you can see CARTA."
            print(f"Sign in to the controller in the Chrome window. {message}", file=sys.stderr)

        result = auth._browser_login(
            args.url,
            args.timeout,
            args.browser_path,
            args.driver_path,
            finished,
            temporary_profile=args.temporary_profile,
            on_start=started,
        )
    print(_describe(result))


def _status(args):
    logins = auth.status(args.url, check=not args.no_check)
    if not logins:
        print("No login is stored." if args.url is None else f"No login is stored for {args.url}.")
        return 1
    for login in logins:
        print(_describe(login))
    return 0


def _logout(args):
    if auth.logout(args.url):
        print(f"Removed the stored login for {args.url}.")
        return 0
    print(f"No login is stored for {args.url}.")
    return 1


def _clear_browser(args):
    if auth.clear_browser_profile():
        print("Deleted the Chrome profile of carta-python.")
        return 0
    print("There is no Chrome profile to delete.")
    return 1


def _export(args):
    if sys.stdout.isatty():
        print("This line gives the same access as your controller login. Treat it like a password.", file=sys.stderr)
    print(auth.export_login(args.url))


def _import(args):
    # The login is read from a pipe or asked for, not given as an argument, so that it is not kept in the shell history.
    line = None if sys.stdin.isatty() else sys.stdin.readline()
    print(_describe(auth.import_login(line, check=not args.no_check)))


def _parser():
    parser = argparse.ArgumentParser(prog="carta-python", description="Tools for carta-python.")
    commands = parser.add_subparsers(dest="command", required=True)

    auth_parser = commands.add_parser(
        "auth",
        help="manage logins to CARTA controllers",
        description="Manage the controller logins stored on this computer. A stored login gives scripts the same "
        "access as your controller login; treat it like a password.",
    )
    actions = auth_parser.add_subparsers(dest="action", required=True)

    login = actions.add_parser("login", help="log in to a controller and store the login")
    login.add_argument("url", help="the URL of the controller")
    login.add_argument(
        "--password",
        action="store_true",
        help="log in with a username and password instead of Chrome (controllers with local authentication only)",
    )
    login.add_argument("--username", help="the username for --password; asked for if omitted")
    login.add_argument("--timeout", type=float, default=600, help="seconds to wait for the login (default: 600)")
    login.add_argument(
        "--temporary-profile",
        action="store_true",
        help="use a new Chrome profile and delete it afterwards, so that no Google or other sign-in is kept",
    )
    login.add_argument("--browser-path", help="the path of Chrome or Chromium, if it is not found")
    login.add_argument("--driver-path", help="the path of chromedriver, if Selenium Manager cannot provide it")
    login.set_defaults(func=_login)

    status = actions.add_parser("status", help="show the stored logins")
    status.add_argument("url", nargs="?", help="show only the login for this controller")
    status.add_argument(
        "--no-check", action="store_true", help="do not ask the controllers whether they accept the logins"
    )
    status.set_defaults(func=_status)

    logout = actions.add_parser("logout", help="remove the stored login for a controller")
    logout.add_argument("url", help="the URL of the controller")
    logout.set_defaults(func=_logout)

    clear_browser = actions.add_parser(
        "clear-browser",
        help="delete the Chrome profile which keeps your Google or other sign-in between logins",
    )
    clear_browser.set_defaults(func=_clear_browser)

    export = actions.add_parser("export", help="print the stored login as one line, to import it on another computer")
    export.add_argument("url", help="the URL of the controller")
    export.set_defaults(func=_export)

    import_ = actions.add_parser(
        "import",
        help="store a login exported on another computer",
        description="Store a login exported on another computer. Paste it when asked (it is not shown), or pipe it "
        "in, for example from a file which only you can read.",
    )
    import_.add_argument("--no-check", action="store_true", help="store the login without asking the controller")
    import_.set_defaults(func=_import)

    return parser


def main(argv=None):
    """Run the ``carta-python`` command.

    Parameters
    ----------
    argv : list of strings, optional
        The command line arguments, without the program name. The default is :obj:`sys.argv`.

    Returns
    -------
    integer
        The exit status.
    """
    args = _parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except CartaScriptingException as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
