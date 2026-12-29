# Using Publisher Pro between offices (VPN)

Network sharing (Company > Network Sharing) is for computers on the **same local
network**, such as one office. Connections are encrypted, but the port should not
be opened to the internet.

For a second office or working from home, connect the computers with a **VPN**,
then use network sharing as if they were in the same office:

1. Install a VPN that makes the computers appear on one private network. Easy
   options for small businesses: **Tailscale** (no router changes; free for small
   teams) or **WireGuard** (built into Linux; needs a router port forward).
2. Install it on the computer that holds the data and on each other computer,
   and sign them into the same VPN account or network.
3. On the computer with the data, turn on Company > Network Sharing. Note its VPN
   address (for Tailscale, the 100.x.x.x address or its machine name).
4. On the other computer, at the login screen choose **Connect to another
   computer…**, enter that VPN address and port 8766, and check the fingerprint.

Keep the computer with the data switched on during working hours, and keep its
automatic backups on (Company > Backup and Restore > Automatic backups…).
