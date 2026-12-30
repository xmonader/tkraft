"""PhoneField: a country calling code chosen from a list, and the number beside it. Standard library only.

    phone = PhoneField(form, country="EG")
    phone.on_change = lambda number: print(number)    # "+201001234567", or None

``value`` is the number in E.164 form ("+", the calling code, the number; at most 15 digits), or None while the
field is empty or what is in it is not such a number; ``error`` then says why. The number box takes digits, spaces,
dots, hyphens and brackets. The trunk prefix dialled inside a country is dropped: one leading 0, except in the
countries whose numbers keep it, and the other prefixes in ``TRUNK``. A number typed or pasted with "+" picks its own country.

Only the shape is checked: the calling code exists, the number has at least four digits and the whole has at most
fifteen. Whether a country really has such a number is not checked. ``countries`` is the table of calling codes.
"""

from __future__ import annotations

import re
import tkinter as tk
from typing import Any

from . import fieldbox as fieldbox
from . import gridcombo as gridcombo
from . import look as look

MAX_DIGITS, FEWEST = 15, 4  # of the whole number, and of the part after the calling code
MAX_TEXT = 60  # longer text than this is not a phone number
KEEP_ZERO = frozenset(("IT", "VA", "SM", "CI", "CG", "BJ", "GA"))  # their numbers start with 0 also from abroad
# Trunk prefixes other than one 0, and the lengths a number can have without it: only then are they taken off.
TRUNK = {"RU": ("8", (10,)), "KZ": ("8", (10,)), "BY": ("80", (9,)), "TM": ("8", (8,)), "HU": ("06", (8, 9))}
# The country that a calling code used by several stands for when nothing says which.
FIRST = {"1": "US", "7": "RU", "39": "IT", "44": "GB", "47": "NO", "61": "AU", "212": "MA", "262": "RE", "290": "SH", "358": "FI",
         "590": "GP", "599": "CW"}

_TABLE = """
AF 93 Afghanistan|AC 247 Ascension Island|AX 358 Aland Islands|AL 355 Albania|DZ 213 Algeria|AS 1 American Samoa|AD 376 Andorra|AO 244 Angola
AI 1 Anguilla|AG 1 Antigua and Barbuda|AR 54 Argentina|AM 374 Armenia|AW 297 Aruba|AU 61 Australia|AT 43 Austria
AZ 994 Azerbaijan|BS 1 Bahamas|BH 973 Bahrain|BD 880 Bangladesh|BB 1 Barbados|BY 375 Belarus|BE 32 Belgium|BZ 501 Belize
BJ 229 Benin|BM 1 Bermuda|BT 975 Bhutan|BO 591 Bolivia|BA 387 Bosnia and Herzegovina|BW 267 Botswana|BR 55 Brazil
IO 246 British Indian Ocean Territory|VG 1 British Virgin Islands|BN 673 Brunei|BG 359 Bulgaria|BF 226 Burkina Faso
BI 257 Burundi|KH 855 Cambodia|CM 237 Cameroon|CA 1 Canada|CV 238 Cape Verde|BQ 599 Caribbean Netherlands
KY 1 Cayman Islands|CF 236 Central African Republic|TD 235 Chad|CL 56 Chile|CN 86 China|CX 61 Christmas Island
CC 61 Cocos (Keeling) Islands|CO 57 Colombia|KM 269 Comoros|CG 242 Congo|CD 243 Congo (DRC)|CK 682 Cook Islands
CR 506 Costa Rica|CI 225 Cote d'Ivoire|HR 385 Croatia|CU 53 Cuba|CW 599 Curacao|CY 357 Cyprus|CZ 420 Czechia|DK 45 Denmark
DJ 253 Djibouti|DM 1 Dominica|DO 1 Dominican Republic|EC 593 Ecuador|EG 20 Egypt|SV 503 El Salvador|GQ 240 Equatorial Guinea
ER 291 Eritrea|EE 372 Estonia|SZ 268 Eswatini|ET 251 Ethiopia|FK 500 Falkland Islands|FO 298 Faroe Islands|FJ 679 Fiji
FI 358 Finland|FR 33 France|GF 594 French Guiana|PF 689 French Polynesia|GA 241 Gabon|GM 220 Gambia|GE 995 Georgia
DE 49 Germany|GH 233 Ghana|GI 350 Gibraltar|GR 30 Greece|GL 299 Greenland|GD 1 Grenada|GP 590 Guadeloupe|GU 1 Guam
GT 502 Guatemala|GG 44 Guernsey|GN 224 Guinea|GW 245 Guinea-Bissau|GY 592 Guyana|HT 509 Haiti|HN 504 Honduras
HK 852 Hong Kong|HU 36 Hungary|IS 354 Iceland|IN 91 India|ID 62 Indonesia|IR 98 Iran|IQ 964 Iraq|IE 353 Ireland
IM 44 Isle of Man|IL 972 Israel|IT 39 Italy|JM 1 Jamaica|JP 81 Japan|JE 44 Jersey|JO 962 Jordan|KZ 7 Kazakhstan|KE 254 Kenya
KI 686 Kiribati|XK 383 Kosovo|KW 965 Kuwait|KG 996 Kyrgyzstan|LA 856 Laos|LV 371 Latvia|LB 961 Lebanon|LS 266 Lesotho
LR 231 Liberia|LY 218 Libya|LI 423 Liechtenstein|LT 370 Lithuania|LU 352 Luxembourg|MO 853 Macao|MG 261 Madagascar
MW 265 Malawi|MY 60 Malaysia|MV 960 Maldives|ML 223 Mali|MT 356 Malta|MH 692 Marshall Islands|MQ 596 Martinique
MR 222 Mauritania|MU 230 Mauritius|YT 262 Mayotte|MX 52 Mexico|FM 691 Micronesia|MD 373 Moldova|MC 377 Monaco|MN 976 Mongolia
ME 382 Montenegro|MS 1 Montserrat|MA 212 Morocco|MZ 258 Mozambique|MM 95 Myanmar|NA 264 Namibia|NR 674 Nauru|NP 977 Nepal
NL 31 Netherlands|NC 687 New Caledonia|NZ 64 New Zealand|NI 505 Nicaragua|NE 227 Niger|NG 234 Nigeria|NU 683 Niue
NF 672 Norfolk Island|KP 850 North Korea|MK 389 North Macedonia|MP 1 Northern Mariana Islands|NO 47 Norway|OM 968 Oman
PK 92 Pakistan|PW 680 Palau|PS 970 Palestine|PA 507 Panama|PG 675 Papua New Guinea|PY 595 Paraguay|PE 51 Peru|PH 63 Philippines
PL 48 Poland|PT 351 Portugal|PR 1 Puerto Rico|QA 974 Qatar|RE 262 Reunion|RO 40 Romania|RU 7 Russia|RW 250 Rwanda
BL 590 Saint Barthelemy|SH 290 Saint Helena|KN 1 Saint Kitts and Nevis|LC 1 Saint Lucia|MF 590 Saint Martin
PM 508 Saint Pierre and Miquelon|VC 1 Saint Vincent and the Grenadines|WS 685 Samoa|SM 378 San Marino|ST 239 Sao Tome and Principe
SA 966 Saudi Arabia|SN 221 Senegal|RS 381 Serbia|SC 248 Seychelles|SL 232 Sierra Leone|SG 65 Singapore|SX 1 Sint Maarten
SK 421 Slovakia|SI 386 Slovenia|SB 677 Solomon Islands|SO 252 Somalia|ZA 27 South Africa|KR 82 South Korea|SS 211 South Sudan
ES 34 Spain|LK 94 Sri Lanka|SD 249 Sudan|SR 597 Suriname|SJ 47 Svalbard and Jan Mayen|SE 46 Sweden|CH 41 Switzerland|SY 963 Syria
TW 886 Taiwan|TJ 992 Tajikistan|TZ 255 Tanzania|TH 66 Thailand|TL 670 Timor-Leste|TG 228 Togo|TK 690 Tokelau|TO 676 Tonga|TA 290 Tristan da Cunha
TT 1 Trinidad and Tobago|TN 216 Tunisia|TR 90 Turkey|TM 993 Turkmenistan|TC 1 Turks and Caicos Islands|TV 688 Tuvalu
VI 1 U.S. Virgin Islands|UG 256 Uganda|UA 380 Ukraine|AE 971 United Arab Emirates|GB 44 United Kingdom|US 1 United States
UY 598 Uruguay|UZ 998 Uzbekistan|VU 678 Vanuatu|VA 39 Vatican City|VE 58 Venezuela|VN 84 Vietnam|WF 681 Wallis and Futuna
EH 212 Western Sahara|YE 967 Yemen|ZM 260 Zambia|ZW 263 Zimbabwe
"""


def _read_table() -> dict[str, tuple[str, str]]:
    found = {}
    for entry in re.split(r"[|\n]", _TABLE.strip()):
        iso, code, name = entry.split(" ", 2)
        found[iso] = (code, name)
    return found


countries: dict[str, tuple[str, str]] = _read_table()  # ISO 3166 letters: (calling code, English name)


def split_number(text: str, country: str = "") -> tuple[str, str]:
    """The country and the national digits of a number written with "+". ``country`` is kept when it has the code."""
    digits = re.sub(r"[\s().\-/]", "", text)
    if not re.fullmatch(r"\+[0-9]+", digits):
        raise ValueError(f"{text!r} is not a number with a + and a calling code")
    digits = digits[1:]
    for size in (3, 2, 1):  # no calling code is the start of another, so the order does not change the answer
        code = digits[:size]
        sharing = [iso for iso, (found, _name) in countries.items() if found == code]
        if sharing:
            iso = country if country in sharing else FIRST.get(code, sharing[0])
            return iso, digits[size:]
    raise ValueError(f"{text!r} starts with no calling code")


def e164(text: str, country: str) -> str:
    """The number of ``text`` in E.164 form; a number without "+" is one of ``country``. Raises ValueError."""
    if len(text) > MAX_TEXT:
        raise ValueError("The number is too long")
    text = text.strip()
    if text.startswith("+"):
        country, national = split_number(text, country)
    else:
        if not re.fullmatch(r"[0-9\s().\-/]*", text):
            raise ValueError("A number has digits, spaces, dots, hyphens and brackets only")
        national = re.sub(r"[^0-9]", "", text)
        if not country:
            raise ValueError("Choose the country")
    code = countries[country][0]
    # A number of the North American plan never starts with 1, so an eleventh digit in front is the trunk prefix.
    prefix, lengths = TRUNK.get(country, ("1", (10,)) if code == "1" else ("", ()))
    if prefix and national.startswith(prefix) and len(national) - len(prefix) in lengths:
        national = national[len(prefix):]
    elif national.startswith("0") and country not in KEEP_ZERO:  # also "+44 (0)20 ..."
        national = national[1:]
    if len(national) < FEWEST:
        raise ValueError("The number is too short")
    if len(code) + len(national) > MAX_DIGITS:
        raise ValueError("The number is too long")
    return f"+{code}{national}"


class _NumberBox(fieldbox.FieldBox):
    """The box of the number."""

    def __init__(self, master: tk.Misc, variable: tk.StringVar, placeholder: str, **options: Any) -> None:
        super().__init__(master, **options)
        self._make_entry(variable)
        self._hint = look.Hint(self.entry, variable, placeholder)
        self._finish()

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        self._hint.restyle(field, palette["text_muted" if self.state == "normal" else "text_disabled"], self.entry.cget("font"))


class PhoneField(look.StateOption, look.Watchable, tk.Frame):
    """A choice of country and a box for the number; ``value`` is the number in E.164 form or None."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(
        self,
        master: tk.Misc,
        value: str | None = None,
        country: str = "",
        placeholder: str = "Phone number",
        state: str = "normal",
        **options: Any,
    ) -> None:
        self._check_state(state)
        width = options.pop("width", 18)
        super().__init__(master, **options)
        self._init_watch()
        self._init_state(state)
        self.error = ""
        self._last: str | None = None
        self._quiet = False
        self._text = tk.StringVar(self)
        rows = [{"iso": iso, "name": name, "code": f"+{code}", "short": f"{iso} +{code}"}
                for iso, (code, name) in sorted(countries.items(), key=lambda item: item[1][1])]
        self.country_box = gridcombo.GridCombo(
            self, rows, columns=[{"key": "name", "heading": "Country"}, {"key": "iso", "heading": "ISO"}, {"key": "code", "heading": "Code"}],
            key="iso", text="short", placeholder="Code", state=state, width=9)
        self.number_box = _NumberBox(self, self._text, placeholder, state=state, width=width)
        self.country_box.pack(side="left", fill="y")
        self.number_box.pack(side="left", fill="both", expand=True, padx=(look.px(self, 8), 0))
        self.country_box.value = self._known(country)
        self.value = value
        self.country_box.watch(self._edited)
        look.trace(self, self._text, self._edited)
        self.number_box.entry.bind("<FocusOut>", lambda _event: self._check(), add="+")
        for key in ("<Return>", "<KP_Enter>"):
            self.number_box.entry.bind(key, lambda _event: self._check(), add="+")

    @staticmethod
    def _known(country: str | None) -> str | None:
        if not country:
            return None
        if not isinstance(country, str) or country.upper() not in countries:
            raise ValueError(f"country must be the two letters of a country in the table, not {country!r}")
        return country.upper()

    # -- the parts -----------------------------------------------------------------------------------
    @property
    def country(self) -> str:
        """The two letters of the chosen country, "" when none is chosen."""
        return self.country_box.value or ""

    @country.setter
    def country(self, country: str) -> None:
        self.country_box.value = self._known(country)

    @property
    def text(self) -> str:
        """What the number box holds."""
        return self._text.get()

    @property
    def value(self) -> str | None:
        """The number in E.164 form, or None when the field is empty or does not hold one."""
        if not self._text.get().strip():
            return None
        try:
            return e164(self._text.get(), self.country)
        except ValueError:
            return None

    @value.setter
    def value(self, value: str | None) -> None:
        if value is None or value == "":
            country, national = self.country, ""
        else:
            if not isinstance(value, str) or not value.strip().startswith("+"):
                raise ValueError(f'value must be a number that starts with "+" and a calling code, not {value!r}')
            country, national = split_number(value, self.country)
            e164(value, country)  # the length
        self._quiet = True
        try:
            self.country_box.value = country or None
            self._text.set(national)
        finally:
            self._quiet = False
        self._show_error("")
        self._tell()

    def focus_set(self) -> None:
        self.number_box.focus_set()

    focus = focus_set  # type: ignore[assignment]

    # -- following the typing ------------------------------------------------------------------------
    def _edited(self) -> None:
        if self._quiet:
            return
        text = self._text.get().strip()
        if text.startswith("+") and len(text) <= MAX_TEXT:  # the number says its own country
            try:
                country, _national = split_number(text, self.country)
            except ValueError:
                country = ""
            if country and country != self.country:
                self._quiet = True
                try:
                    self.country_box.value = country
                finally:
                    self._quiet = False
        if self.error:
            self._check()
        self._tell()

    def _check(self) -> None:
        """Say what is wrong. A good number typed with "+" is left showing only its national part."""
        text = self._text.get().strip()
        try:
            if text:
                e164(text, self.country)
        except ValueError as error:
            self._show_error(str(error))
            return
        self._show_error("")
        if text.startswith("+"):
            national = split_number(text, self.country)[1]
            self._quiet = True
            try:
                self._text.set(national)
            finally:
                self._quiet = False

    def _show_error(self, error: str) -> None:
        self.error = error
        self.number_box.invalid = bool(error)

    def _tell(self) -> None:
        value = self.value
        if value != self._last:
            self._last = value
            self._changed()

    def _apply_enabled(self) -> None:
        for part in (self.country_box, self.number_box):
            part.configure(state=self.state)


__all__ = ["PhoneField", "countries", "e164", "split_number"]
