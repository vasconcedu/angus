# Angus

A terminal-based, MacGyver-themed research references navigator for the discerning PhD student who engineers his own way.

---

<img src="angus.png" height="200px" />

**Welcome to the lab, Mac.**

> "If you don't have the right equipment for the job, you just have to make it yourself." 📎

When the Phoenix Foundation sends you into the field, you can't carry a mainframe in your backpack. You need tools that work anywhere--no network, no cloud, no fuss. Angus is a PhD research navigator that runs right there in your terminal, built from nothing but Python and SQLite. It's the kind of improvised solution that gets the job done when the stakes are high and the resources are low.

---

## Home Screen Navigation & Actions

| Key | Action | Description |
|-----|--------|-------------|
| `up` / `down` | Navigate | Move through the references |
| `enter` / `e` | View / edit | View / edit the selected reference |
| `n` | New | Add a new reference to the database |
| `d` | Delete | Delete the selected reference |
| `o` | Open PDF | Open the associated PDF in your default viewer |
| `s` | Cycle status | 📕 Unread -> 📖 Reading -> ✅ Read -> 🚩 Flagged |
| `r` | Refresh | Reload the database |
| `g` | Snowball graph | Show the full ASCII snowball graph |
| `ctrl+q` | Exit | Quit Angus |
| `?` | Help | Show help screen |

---

## View / Edit Screen Shortcuts

| Key | Action |
|-----|--------|
| `tab` | Move between fields |
| `ctrl+s` | Save the reference |
| `ctrl+o` | Open the PDF (if path is set) |
| `ctrl+l` | Manage citations for this reference |
| `ctrl+c` | Copy selected text in Notes field to system clipboard |
| `ctrl+v` | Paste system clipboard into Notes field |
| `esc` | Cancel and return to the home screen |

---

## Database Reference

- **ID:** auto-generated unique paper identifier;
- **Alias:** auto-generated human-readable unique paper identifier;
- **Title:** paper title;
- **Authors:** comma-separated list of paper authors;
- **Year:** publication year;
- **Venue:** journal / conference / workshop / etc.;
- **DOI:** Digital Object Identifier;
- **URL:** link to the paper online;
- **PDF Path:** local file path to the PDF. Press `o` to open it directly in your system's default PDF reader;
- **Notes:** free-form text for snowballing thoughts;
- **Tags:** comma-separated tags for filtering--e.g. security, energy, review, etc.;
- **Status:** 📕 Unread / 📖 Reading / ✅ Read / 🚩 Flagged;
- **Priority:** numeric priority--higher = more important--, sorts to top.

---

## Phoenix Foundation Tips

- **Keep it local.** Store your PDFs in a dedicated folder and point the global PDF path to them. When you're deep undercover, the last thing you need is a network connection to access your research;
- **Tag aggressively.** Use tags to cluster related topics--it beats sorting through a hundred files by hand;
- **Notes are gold.** Track why you picked the paper, what it's about, how any experiments were developed and what were their results, etc. Future you will thank you;
- **Prioritize.** Set high priority on seminal papers so they always stay at the top of your list;
- **Filter by status.** The dropdown lets you focus on one archive at a time--see only what you're currently working on;
- **Database is just SQLite.** You can query `angus.db` directly with any SQLite tool, back it up, or version it with Git.

---

##  Install & Launch

### Disclaimer

Angus was developed using AI and tested exclusively on my Arch Linux box using the Xfce Terminal. It may or may not work on other distros or terminal emulators. I haven't checked, and I don't plan to.

No support will be provided for other platforms. Use at your own risk. If you run into issues, you're welcome to fix them yourself (or do yourself a favor and switch to Arch Linux + Xfce 💙🐁).

### xclip

Make sure `xclip` is installed so copying and pasting in the Notes field works with your system clipboard:

```bash
# Arch Linux
sudo pacman -S xclip
```

### Run Angus

```bash
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt
python3 angus.py
```

That's it. Pure Python, a local database, and your terminal. Just the essentials, rigged together to work.

---

> "Only a fool is sure of anything, a wise man keeps on guessing." 📎