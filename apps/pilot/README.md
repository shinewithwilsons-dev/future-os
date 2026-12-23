# Future Pilot 0.1

Screen control for Future OS. It lets the Ultron assistant (or you, from the
command line) press buttons, open menus and fill in text fields in desktop
apps. It works through the Linux accessibility tree (AT-SPI), so it works on
KDE Plasma under Wayland and does not move the mouse or read the screen's pixels.

## Safety rules (built in, not settings)
- Every click and every typing step opens an on-top "Allow once / Deny / Stop
  Pilot" box. No answer in 30 seconds means Deny.
- Password and secret fields (password, PIN, card number, private key) are
  never shown to the assistant and are refused without asking.
- Pilot will not control terminals, password managers, login or unlock
  screens, polkit prompts, System Settings, Future Shield, or its own dialog.
- Stop at any time: Meta+Esc, "Stop Pilot" in the approval box, the orb's
  right-click menu, or `future-pilot stop`. `future-pilot resume` allows it again.
- Every action is logged to `$XDG_RUNTIME_DIR/future-pilot/actions.log`.

## Use
    future-pilot apps            # list apps
    future-pilot describe 3      # list controls in app 3
    future-pilot click 3 0.2.5   # press a control (asks first)
    future-pilot type 3 0.4 "Hello"
    future-pilot mcp             # MCP server that Open Ultron starts

## Tests
    python3 -m pytest tests      # 13 tests, mock backend
