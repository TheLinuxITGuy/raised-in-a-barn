# 🐄 raised-in-a-barn

> *"Were you raised in a barn?! Turn that computer off when you're done with it!"*
> — every parent, forever

Kids will play on a computer for six hours straight, then walk away from it mid-sentence and leave it running until the heat death of the universe.

You could ask them to shut it down. You could ask them **again**. Or you could let systemd do the parenting.

**raised-in-a-barn** powers off a Linux computer after 5 minutes without keyboard, mouse or game controller activity. The joke is the name. The script is serious.

## What it does

- ⏱️ Shuts down after **5 minutes** of no input (configurable)
- ⚠️ Shows a **60-second warning** on the desktop; touching anything cancels it
- 🎮 Counts **game controllers** as activity, so nobody gets cut off mid-boss-fight
- 🖥️ Doesn't depend on X11 or Wayland, and runs at the **login screen** too
- 🪳 Not fooled by slight mouse jitter, stick drift, or a book lying on the space bar
- 📦 Waits if a **system update** is blocking shutdown
- 💤 Restarts the timer when the computer wakes from sleep
- 🔁 Starts at every boot
- 🐍 One Python file, standard library only

Tested on **Linux Mint** and **Bazzite**. It should work on any 64-bit Linux distro with systemd and Python 3.9 or newer.

## Before you install

> [!WARNING]
> This forces a shutdown. It does not ask, and it does not save anybody's homework.

It only knows about input devices, so these do **not** count as activity:

- Watching a movie or listening to music
- Downloads, including Steam games
- Remote sessions such as SSH
- Anything else left running on its own (renders, servers, AFK farms)

Please don't put it on your server.

## Install

```bash
git clone https://github.com/TheLinuxITGuy/raised-in-a-barn.git
cd raised-in-a-barn
sudo bash install.sh
```

Check that it's alive:

```bash
systemctl status idle-shutdown
```

The service has the boring name `idle-shutdown`.

### Try it without shutting anything down

```bash
sudo systemctl stop idle-shutdown
sudo /usr/local/bin/idle-shutdown --dry-run --idle-seconds 60
```

Hands off the keyboard. After 30 seconds you get the warning, and after 60 it prints `DRY RUN: would power off now`. Then turn the real one back on:

```bash
sudo systemctl start idle-shutdown
```

## Settings

Edit `/etc/idle-shutdown.conf`:

| Setting | Default | What it does |
|---|---|---|
| `IDLE_MINUTES` | `5` | Minutes without input before shutdown. Minimum `1` |
| `WARN_SECONDS` | `60` | How long before shutdown to warn. `0` means no warning |
| `CONTROLLERS` | `yes` | `no` means only keyboard and mouse count |

The warning never takes up more than half the idle time. Apply your changes with:

```bash
sudo systemctl restart idle-shutdown
```

## How it works

A small root service reads the kernel's input devices in `/dev/input` four times a second. It only checks **whether** something happened. Keystrokes are never logged, stored or sent anywhere, and it never touches the network. It's one short file, so [read it yourself](idle-shutdown.py).

When the time is up, it runs `systemctl poweroff -i`.

## Watch it judge your children

```bash
journalctl -fu idle-shutdown
```

## FAQ

**Can my kid turn it off?**
Only with root. If your kid has `sudo`, you have a different project ahead of you.

**My kid found a mouse jiggler.**
Congratulations, you're raising an engineer.

**The warning didn't show up.**
Full-screen games can hide it, and Steam gaming mode may not display desktop notifications. The shutdown still happens.

**Does it work on spouses?**
It works on anyone who walks away from a computer. Use at your own risk.

## Uninstall

```bash
sudo bash install.sh --uninstall
```

This removes the script, the service and the settings file.

## License

[MIT](LICENSE)
