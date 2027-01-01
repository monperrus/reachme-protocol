# reachme-protocol

One machine-readable file, `contact.yaml`, says how to reach you: which channels, in which order, for what.
People and AI agents read it. Single fields in it, such as a mobile number, can be encrypted for the people
you choose; everything else stays readable.

The file is YAML. Its content is a [JSContact](https://www.rfc-editor.org/rfc/rfc9553) card with a few extra properties,
which start with `reachme:`. [`reachme/schema.json`](reachme/schema.json) defines them,
[`examples/contact.yaml`](examples/contact.yaml) shows them. [`docs/index.html`](docs/index.html) explains the format to
people; GitHub Pages serves it at <https://monperrus.github.io/reachme-protocol/> once the repository is public.

## Use

```bash
pip install -e '.[dev]'
reachme init-key                     # once: your secret key goes to the keyring, the public one is printed
                                     # put the public one in the card, as "reachme:ownerKey"
reachme check contact.yaml           # silent when valid
reachme show contact.yaml            # also --format markdown, --format footer, --json

# Encrypt one field. The value comes on standard input.
reachme seal contact.yaml phones/mobile/number --circle family-friends \
  --unlock passkey --unlock telegram --hint "Ask me in our chat" --routes routes.json

reachme code age1...                 # the digits to compare with the person, by voice
reachme grant contact.yaml --routes routes.json --name Ada --circle family-friends --key age1...
reachme link contact.yaml --routes routes.json --key age1... --via telegram
reachme revoke contact.yaml --routes routes.json --name Ada
```

To answer Telegram requests automatically, tie a person to an account with `grant --account telegram:12345`, then:

```bash
tg.py --json inbox > inbox.json
reachme respond contact.yaml --routes routes.json --via telegram --inbox inbox.json --state state.json \
  --send tg.py send {to} --stdin --reply-to {message_id}
```

Only a known account that sends its own known key gets a link. Other requests are printed, with the code to compare.

`routes.json` lists who may unlock what. It is private: never publish it. `--routes google` keeps this list in your
Google Contacts instead, in a custom field named `reachme` of each person. Access is given once:

```bash
reachme google-login < client_secret.json   # an OAuth client of type "Desktop app", with the People API enabled
```

Google refuses this for an account with Advanced Protection. `--routes exchange` keeps the list in the address book of
an Exchange server instead: a category such as `reachme: family-friends` shows on the contact, the keys are in a hidden
property. It reads `~/.config/reachme/config.toml`; when that is missing, the command prints the lines that it needs.

## How a reader opens a field

`web/unlock.html` and `web/unlock.js` go next to `contact.yaml` on your site.

- **Passkey**: the reader creates a passkey on the page and sends you the public key that it shows. After
  `reachme grant`, and once the new file is published, one tap opens their fields.
- **Chat** (Signal, WhatsApp, Telegram, SMS): the page prepares a message with a public key. `reachme link` prints
  the answer, a link that only the browser that asked can open. The chat company sees nothing it can decrypt.
- **Command line**: any [age](https://age-encryption.org) key works: `age --decrypt` opens the field.

## Limits

- The file is public. Someone who could once open a field can keep its value; `revoke` only locks later versions.
- Compare the code before `grant`. Without that, a chat company could put its own key in place of the reader's.
- Whoever controls the site that serves the page could change the page and read what it decrypts.
- The keys are X25519, not post-quantum: an old copy of the file could be opened by a future quantum computer.

## Develop

```bash
pytest && ruff check . && mypy reachme tests
npm ci --ignore-scripts && npm run build && npm test
npm run test:chrome                  # real Chrome, with a virtual passkey
```
