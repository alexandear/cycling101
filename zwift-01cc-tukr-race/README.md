# Zwift race results

Builds a styled HTML results page, split into Men and Women tables, from a
Zwift event page saved as `.mhtml`.

Each rider's gender (to split the tables), avatar, age, weight, height, racing score, level, lifetime distance, FTP (also per kg of weight), power source and platform are read from their
Zwift athlete profile. The Zwift API token is taken from the zwift.com login in
Chrome, so no password or stored token is needed.

## Requirements

- [uv](https://docs.astral.sh/uv/)
- macOS with Google Chrome, signed in to zwift.com

## Export the event page

1. Open the event on zwift.com, e.g.
   `https://www.zwift.com/eu/events/view/5814633/7504719/1#results`.
2. Open the **Results** tab and wait until all riders are loaded.
3. Save the page in Chrome as **Webpage, Single File** (`.mhtml`) into `exported/`.

## Generate the results page

Sign in to zwift.com in Chrome, then:

```sh
uv run results.py exported/EVENT.mhtml -o results.html
```

A CSV with every rider's data is written next to the HTML (same name, `.csv`).
Each rider's profile is fetched from the Zwift API, one request per rider.

Dependencies are declared inline in `results.py`, so `uv run` installs them.

The default output, `Race_results_28112026_01CC_TUKR.html`, is committed;
regenerate it after changing `results.py` or `template.html`. The CSV holds
riders' age, weight, height and heart rate, so it is git-ignored and never deployed.

Options:

| Option | Description |
| --- | --- |
| `-o`, `--output` | Output HTML file |
| `--csv` | CSV with all rider data (default: output name with `.csv`) |
| `--event-url` | Link to the event page shown in the header |
| `--zwift-url` | Link to the Zwift event page shown in the header |
| `--youtube-url` | Link to the YouTube live stream shown in the header |
| `--clubs` | CSV with `name,club` rows that override clubs parsed from rider names |

Example `clubs.csv`:

```csv
Igor Ivchenko,BFCC
```

The page layout lives in `template.html`.

## Deploy to Netlify

The page is published at <https://zwift-01cc-tukr-race.netlify.app>. The
Netlify project `zwift-01cc-tukr-race` belongs to the
`oleksander.red.ko@gmail.com` account.

Sign in once:

```sh
npx netlify-cli login
```

Deploy the generated page:

```sh
mkdir -p site
cp Race_results_28112026_01CC_TUKR.html site/index.html
npx netlify-cli deploy --prod --site zwift-01cc-tukr-race --no-build
```

Run the deploy from the repository root so the security headers in
`netlify.toml` are applied, then check them once the page is public:

```sh
curl -sI https://zwift-01cc-tukr-race.netlify.app | grep -i content-security-policy
```

New projects may have visitor access protection turned on, which answers with
HTTP 401 and redirects to a Netlify login. To make the page public, open
**Project configuration → Access & security → Visitor access** and set
**Site protection** to **No protection**.
