# Polkit privilege boundary

## Design

The installed GUI launcher invokes only `/usr/libexec/oyo-portable-system-creator-gui` through `pkexec`. The `jp.openyellowos.oyo-portable-system-creator.run` action binds `org.freedesktop.policykit.exec.path` to that exact path. No `argv1` annotation is needed because the helper has a dedicated path and accepts no arguments. The action keeps `allow_any=no`, `allow_inactive=no`, and `allow_active=auth_admin`.

The helper is a Python script installed at that fixed path, but does not accept a program, module, source root, or script argument. It fails closed unless it is root, invoked at the expected path with no arguments, and both the helper and installed `src` tree are root-owned, non-symlinked, and not group/world writable. It changes to the fixed `/usr/share/oyo-portable-system-creator` tree and uses isolated Python (`-I`) to import only the installed application entrypoint. The caller's Python/Qt/plugin/runtime variables and working directory are not used to select privileged code.

`org.freedesktop.policykit.exec.allow_gui=true` is retained only for the current legacy root-GUI architecture. Per the pkexec contract this preserves `DISPLAY` and `XAUTHORITY`, required by the existing X11/XWayland GUI path. The helper constructs a fresh child environment containing a fixed system `PATH`, only those display values, and the small locale allow-list. It does not forward `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, the session bus address, `QT_*`, or Python paths. The annotation is not an authorization relaxation; the active/inactive/remote defaults remain explicit. Root GUI on X11/XWayland still shares the user's display server and is not equivalent to a separated unprivileged GUI plus privileged backend. That architectural separation remains a possible later improvement.

The old `/usr/lib/policykit-1/oyo-portable-system-creator` wrapper is removed. It was not the desktop entrypoint and performed another `pkexec`, causing a redundant/recursive authorization route. Source-checkout launch now runs the checkout directly as the invoking user for development; it never calls the installed privileged helper. Use an installed Debian package to exercise privileged behavior.

## Non-destructive test plan for an authorized target PC

These checks are for a later test after an authorized package installation. Do not use USB creation, format, partition, or write operations. Do not enable shell tracing or record passwords/authentication dialog contents. The project change itself does not install packages or change host Polkit rules.

1. Read the installed action definition and defaults:

   ```sh
   pkaction --verbose --action-id jp.openyellowos.oyo-portable-system-creator.run
   stat -c '%U:%G %a %n' /usr/libexec/oyo-portable-system-creator-gui
   ```

   Expect the path-bound action to report `allow_any=no`, `allow_inactive=no`, `allow_active=auth_admin`; the helper should be root-owned and not group/world writable (normally `root:root 755`). This is a configuration check, not proof that an invocation selected the action.

2. To observe actual selection, in a local terminal start a system-bus monitor limited to Polkit authorization calls, then launch the installed GUI from another terminal:

   ```sh
   sudo dbus-monitor --system "type='method_call',interface='org.freedesktop.PolicyKit1.Authority',member='CheckAuthorization'"
   ```

   In the matching `CheckAuthorization` call, inspect locally the action-id string that follows the subject struct. It should be `jp.openyellowos.oyo-portable-system-creator.run`, not `org.freedesktop.policykit.exec`. The request contains process/session metadata; do not save or share the raw monitor output. This method-call filter does not monitor the authentication agent's response. Stop the monitor after the check.

3. From an active local graphical session, launch `oyo-portable-system-creator` in a terminal. Cancel the authentication dialog: expect no GUI and a nonzero/cancel status (pkexec documents 126 for dismissal). Repeat and authenticate normally: expect the GUI to appear, then close it normally without starting a creation operation. The GUI must not appear after cancellation or a failed authorization.

4. Check inactive-session behavior without changing Polkit settings. Use two existing local sessions, verify their state with `loginctl list-sessions` and `loginctl show-session SESSION_ID -p Active -p Remote`, switch so the test session is local but inactive, then launch from that session. Expect no helper/GUI and no authorization prompt; if the desktop cannot retain a usable session agent, record that as an environment limit rather than weakening policy. Repeat action observation if available. Do not mistake a locked screen for an inactive session.

5. For an unexpected invocation, after a test administrator authorizes the request, try only an extra harmless argument such as `pkexec /usr/libexec/oyo-portable-system-creator-gui --help`. Expect the helper to reject it before Python/application startup. Do not substitute another executable, shell, or source-tree path.

6. Repeat steps 2–3 once in a Wayland desktop session and once in an X11 session. Confirm the window appears and closes normally; in the Wayland session the current design may use XWayland because the helper preserves the existing `DISPLAY`/`XAUTHORITY` route. Do not add `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, or session-D-Bus forwarding to silence unrelated Qt warnings. Record session type, whether the GUI worked, and whether the expected action id was observed, but not credentials or raw authentication data.

The action selection and failure-path behavior have automated/mock coverage. Actual action selection, active/inactive classification, authentication-agent behavior, and Wayland/X11 rendering still require this target-OS retest; they are not established by static policy parsing or an isolated package build.
