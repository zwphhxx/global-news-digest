# Optional HTTPS invitation gateway

The default service listens only on loopback. The proxy mode replaces that listener with one systemd Unix socket. Never expose the local HTTP listener or the admin socket through Nginx. Public copies of the publication on other hosts remain independent.

## Before switching

Confirm the hosting and publication scope, the domain and its certificate. Record the running revision, the existing Nginx configuration and its other hostnames. Keep the existing services, member database and published files. Install matching reader code on the server separately from content updates.

1. Map a dedicated host group named gnd-web to the actual Nginx worker GID in the container, accounting for user namespaces. Verify the worker retains this GID. Limit membership to the proxy and reader. The reader service receives it through the drop-in.
2. Substitute the exact lowercase DNS name in both examples and point the server block at the correct certificate chain and private key. Keep certificate keys outside the repository. Install gnd-reader.socket alongside the existing service and https.conf in gnd-reader.service.d. Reload systemd, stop the reader, enable and start its socket, then start the service. Verify the local reader test before changing the live proxy.
3. Mount only /run/gnd-proxy read-only at the same path in Nginx. Arrange for the socket directory to exist before container startup on reboot. Do not mount the state directory. Coordinate any container recreation with other sites. Include the Nginx example under http, test configuration, then reload. Serve only HTTPS. Keep the existing default host unchanged and do not redirect arbitrary hosts to the reader.
4. Before publishing DNS, test with the correct TLS hostname and local resolution override. Check the certificate, other virtual hosts, anonymous article/data denial, redemption, single use, webp, logout and revocation. Check that no reader TCP port is listening. Use only a temporary test identity. Run the checks again after reboot and certificate renewal.

On the server run python3 -B /srv/gnd-reader/app/gnd_access.py followed by status, test, list, invite NAME or revoke NAME. The invitation URL contains a one-time credential. Keep it out of logs and send individually through a private channel. The person redeeming first receives the session. Each additional device needs a new invitation. Reissuing cancels a pending invitation. Revocation permanently disables that nickname.

## Rollback

Disable the news virtual host and remove its DNS record if activated. Test and reload Nginx. Stop the service and disable and stop the socket, remove the HTTPS drop-in and reload systemd. Start the loopback service, verify status and test, and confirm that existing sites are unchanged. If a session was exposed, revoke the affected nickname before a subsequent launch.
