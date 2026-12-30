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
                    "Chrome closes by itself when you are logged in. If it does not, press Enter here when you can "
                    "see CARTA."
                )
                _enter_pressed(finished)
            else:
                message = "Chrome closes by itself when you are logged in."
            print(f"Sign in to the controller in the Chrome window. {message}", file=sys.stderr)

        result = auth._browser_login(
            args.url,
            args.timeout,
            args.browser_path,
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


def _mcp(args):
    try:
        from . import _mcp as server
    except ImportError as e:
        if (e.name or "").split(".")[0] not in ("mcp", "mcp_types", "anyio", "pydantic"):
            raise
        print('The MCP server needs another package: pip install "carta-python[mcp]"', file=sys.stderr)
        return 1
    server.run(args.settings_folder, args.carta)
    return 0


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

    mcp = commands.add_parser(
        "mcp",
        help="let an AI program use the CARTA window which is open on this computer",
        description="Start an MCP server for an AI program, such as Claude Desktop. The program starts this command itself "
        "and talks to it over stdin and stdout.",
    )
    mcp.add_argument("--settings-folder", help="the settings folder of CARTA, if it was started with this option")
    mcp.add_argument(
        "--carta",
        metavar="PATH",
        help="the CARTA which the AI program may start: a desktop app or a server. By default, it looks for an installed one",
    )
    mcp.set_defaults(func=_mcp)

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
    except (KeyboardInterrupt, EOFError):
        # Ctrl+C, or Ctrl+D at a prompt.
        print("Cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
