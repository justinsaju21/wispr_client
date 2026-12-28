# Built-in Manglish Words

All words below are built into [`manglish.py`](manglish.py) and automatically active when **Manglish mode** is turned **ON**.

> **Note:** The first 45 words in `COMMON_MANGLISH_WORDS` are included in Whisper's prompt bias (`MANGLISH_PROMPT`), and all Malayalam-script overrides below run locally at zero latency to prevent Malayalam Unicode script from appearing in your output.

---

## 1. Prompt Vocabulary (`COMMON_MANGLISH_WORDS`)

### Greetings, Address & Slang
`machane`, `aliyan`, `chetta`, `chechi`, `mone`, `mol`, `da`, `di`, `eda`, `edi`, `adipoli`, `pwoli`, `poli`, `kidu`, `mass`, `scene`, `chumma`, `kollam`, `nannayi`, `sherikkum`, `sheri`, `alle`, `aano`, `aayirunnu`, `kuzhappam`, `kuzhappamilla`

### Question Words & Pronouns
`entha`, `enthanu`, `enthina`, `engane`, `evide`, `evde`, `eppo`, `eppozha`, `aara`, `aaranu`, `njan`, `nee`, `nammal`, `njammal`, `ningal`, `avar`, `avan`, `aval`, `ente`, `ninte`, `avante`

### Time & Connectors
`ippo`, `ippozha`, `innu`, `innale`, `naale`, `pinne`, `pakshe`, `ennitu`, `ennittu`, `athanu`, `athukondu`, `koode`, `kurachu`, `valare`, `ellam`, `onnum`, `mathi`, `oru`, `rendu`

### Common Verbs & States
`und`, `undu`, `illa`, `alla`, `venam`, `venda`, `aavam`, `aavum`, `aayi`, `varunnu`, `varam`, `vannu`, `povam`, `povanam`, `pokam`, `poyi`, `poda`, `podi`, `cheyyam`, `cheyyunnu`, `cheythu`, `cheytho`, `parayam`, `paranju`, `parayu`, `ariyaam`, `ariyilla`, `nokkam`, `nokku`, `kaanaam`, `kandu`, `kazhinju`, `kazhichu`, `theernnu`, `thannu`, `eduthu`, `kitti`, `kittilla`, `vilikkam`, `ayakkam`, `irikkam`

### Everyday Nouns
`veedu`, `samayam`, `chaya`, `vellam`, `bhakshanam`, `pani`, `thala`, `paisa`, `vandi`

---

## 2. Malayalam Script → Manglish Overrides (`_WORD_OVERRIDES`)

| Malayalam | Manglish |
| :--- | :--- |
| നാളെ | `naale` |
| ഇന്ന് | `innu` |
| ഇന്നലെ | `innale` |
| ഇപ്പോൾ / ഇപ്പോ | `ippo` |
| എന്താ | `entha` |
| എന്താണ് | `enthanu` |
| എന്തിനാ | `enthina` |
| എങ്ങനെ | `engane` |
| എവിടെ | `evide` |
| എപ്പോൾ | `eppo` |
| ആരാ | `aara` |
| ആരാണ് | `aaranu` |
| ഞാൻ | `njan` |
| നീ | `nee` |
| നമ്മൾ | `nammal` |
| നിങ്ങൾ | `ningal` |
| അവൻ | `avan` |
| അവൾ | `aval` |
| അവർ | `avar` |
| എന്റെ | `ente` |
| നിന്റെ | `ninte` |
| ഉണ്ട് | `und` |
| ഇല്ല | `illa` |
| അല്ല | `alla` |
| ആണ് | `aanu` |
| ആണോ | `aano` |
| ആയിരുന്നു | `aayirunnu` |
| അല്ലേ | `alle` |
| വേണം | `venam` |
| വേണ്ട | `venda` |
| ശരി | `sheri` |
| ശരിക്കും | `sherikkum` |
| പിന്നെ | `pinne` |
| പക്ഷേ | `pakshe` |
| അടിപൊളി | `adipoli` |
| പൊളി | `poli` |
| മച്ചാനേ | `machane` |
| മച്ചാൻ | `machan` |
| അളിയാ | `aliya` |
| ചേട്ടാ | `chetta` |
| ചേച്ചി | `chechi` |
| ചുമ്മാ | `chumma` |
| കുഴപ്പം | `kuzhappam` |
| കുഴപ്പമില്ല | `kuzhappamilla` |
| കൊള്ളാം | `kollam` |
| നന്നായി | `nannayi` |
| കഴിഞ്ഞു | `kazhinju` |
| കഴിച്ചു | `kazhichu` |
| തീർന്നു | `theernnu` |
| വരാം | `varam` |
| വന്നു | `vannu` |
| പോകാം | `pokam` |
| പോയി | `poyi` |
| പോകണം | `pokanam` |
| ചെയ്യാം | `cheyyam` |
| ചെയ്തു | `cheythu` |
| പറയാം | `parayam` |
| പറഞ്ഞു | `paranju` |
| അറിയാം | `ariyaam` |
| അറിയില്ല | `ariyilla` |
| നോക്കാം | `nokkam` |
| കാണാം | `kaanaam` |
| കണ്ടു | `kandu` |
| കിട്ടി | `kitti` |
| കിട്ടില്ല | `kittilla` |
| വിളിക്കാം | `vilikkam` |
| അയക്കാം | `ayakkam` |
| വീട് | `veedu` |
| സമയം | `samayam` |
| ചായ | `chaya` |
| വെള്ളം | `vellam` |
| പണി | `pani` |
| പൈസ | `paisa` |
| വണ്ടി | `vandi` |
| ഒരു | `oru` |
| രണ്ട് | `rendu` |
| മതി | `mathi` |
| എല്ലാം | `ellam` |
| ഒന്നും | `onnum` |
| കുറച്ച് | `kurachu` |
| വളരെ | `valare` |

> Want to add your own extra words anytime? Type them comma-separated into **Custom Words / Spelling** in the Settings UI, or tell me which ones to add to `manglish.py`!
