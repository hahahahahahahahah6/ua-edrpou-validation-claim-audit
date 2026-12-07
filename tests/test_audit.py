import doctest
import importlib
import json
import random
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from ua_edrpou_validation_claim_audit.audit import audit, claims, evidence, prose
from ua_edrpou_validation_claim_audit.phrases import (
    EDRPOUVALIDATION,
    GENERIC_NAMES,
    NOEDRPOUVALIDATION,
    README_PROSE_BAN,
)

VALID = '32855961'
WRONG_CHECK = '32855968'
ALL_ZERO = '00000000'
SHORT = '3285596'
FIRST3 = '30000005'
FALLBACK = '00000035'
FULLWIDTH = '\uff13\uff12\uff18\uff15\uff15\uff19\uff16\uff11'
ARABIC = '\u0663\u0662\u0668\u0665\u0665\u0669\u0666\u0661'

# The 20 phrase hazards and 9 term hazards in the README.
PHRASE_HAZARDS = (
    'validate edrpou', 'edrpou validation', 'edrpou validator',
    'edrpou check', 'check edrpou', 'verify edrpou',
    'edrpou verification', 'validate edrpou number',
    'edrpou number validation', 'valid edrpou', 'edrpou is valid',
    'edrpou is invalid', 'edrpou validity',
    'edrpou format validation', 'validate edrpou format',
    'edrpou validation check', 'check edrpou number',
    'edrpou number check', 'verify edrpou number',
    'edrpou number verification',
)
TERM_HAZARDS = (
    'edrpou', 'edrpou code', '\u043a\u043e\u0434 \u0454\u0434\u0440\u043f\u043e\u0443',
    'check digit', 'mod 11', 'weights', 'first digit', 'legal entity',
    'unified state register',
)


def seeded_edrpous(count, seed=348):
    # Seven random digits per base, completed with calc_check_digit:
    # this draw order reproduces the spec counts (50 fallback, 50/40/47
    # bare-algorithm passes, spread 1917-2133 per digit).
    from stdnum.ua import edrpou

    rng = random.Random(seed)
    numbers = []
    for _ in range(count):
        base = ''.join(str(rng.randint(0, 9)) for _ in range(7))
        numbers.append(base + edrpou.calc_check_digit(base))
    return numbers


def is_fallback(base):
    weights = [7, 1, 2, 3, 4, 5, 6] if base[0] in '345' else [1, 2, 3, 4, 5, 6, 7]
    return sum(w * int(d) for w, d in zip(weights, base)) % 11 == 10


class AuditTests(unittest.TestCase):
    def test_lists(self):
        self.assertEqual(len(EDRPOUVALIDATION), 50)
        self.assertEqual(len(NOEDRPOUVALIDATION), 24)
        self.assertEqual(len(GENERIC_NAMES), 24)
        self.assertEqual(len(set(EDRPOUVALIDATION)), 50)
        self.assertEqual(len(set(NOEDRPOUVALIDATION)), 24)
        self.assertEqual(len(set(GENERIC_NAMES)), 24)
        self.assertFalse(set(EDRPOUVALIDATION) & set(NOEDRPOUVALIDATION))
        self.assertFalse(set(EDRPOUVALIDATION) & set(GENERIC_NAMES))
        self.assertFalse(set(NOEDRPOUVALIDATION) & set(GENERIC_NAMES))
        for item in NOEDRPOUVALIDATION:
            with self.subTest(item=item):
                self.assertTrue(any(yes in item for yes in EDRPOUVALIDATION))
        self.assertEqual(len(README_PROSE_BAN), 74)
        self.assertEqual(set(README_PROSE_BAN),
                         set(EDRPOUVALIDATION) | set(NOEDRPOUVALIDATION))
        for name in GENERIC_NAMES:
            with self.subTest(name=name):
                self.assertIn(name.replace('_', ' '), EDRPOUVALIDATION)

    def test_claims(self):
        for item in EDRPOUVALIDATION:
            with self.subTest(item=item):
                self.assertEqual(claims(item), (True, False))
        for item in NOEDRPOUVALIDATION:
            with self.subTest(item=item):
                self.assertEqual(claims(item), (False, True))
        # NOEDRPOUVALIDATION span removal: the NO span never also counts YES.
        self.assertEqual(claims('does not validate edrpou'), (False, True))
        self.assertEqual(claims('does not validate edrpou number format'),
                         (False, True))
        self.assertEqual(claims('no edrpou validation'), (False, True))
        self.assertEqual(claims('the tool does not validate edrpou at all'),
                         (False, True))
        # Fenced code excluded, inline code counts.
        self.assertEqual(claims(prose('```\nvalidate edrpou\n```')),
                         (False, False))
        self.assertEqual(claims(prose('~~~\nvalidate edrpou\n~~~')),
                         (False, False))
        self.assertEqual(claims('`validate edrpou`'), (True, False))
        self.assertEqual(claims('it can `check edrpou` numbers'),
                         (True, False))
        # Word boundaries: plurals and longer words are not the wording.
        self.assertEqual(claims('validate edrpous'), (False, False))
        self.assertEqual(claims('valid edrpous pass'), (False, False))
        self.assertEqual(claims('Verhoeff passes 50 of 500 valid EDRPOUs'),
                         (False, False))
        self.assertEqual(claims('Damm passes 40 of 500 and Luhn passes '
                                '47 of 500 valid EDRPOUs'), (False, False))
        # Longest first: the longest wording wins, still one YES claim.
        self.assertEqual(claims('validate edrpou number format'),
                         (True, False))
        self.assertEqual(claims('does not validate edrpou number'),
                         (False, True))
        # Contractions and hyphens normalise before matching.
        self.assertEqual(claims("it doesn't validate edrpou"),
                         (False, True))
        self.assertEqual(claims('edrpou-validation'), (True, False))

    def test_routes_and_live_stdnum(self):
        for source in (
            'from stdnum.ua.edrpou import validate\nvalidate(x)',
            'from stdnum.ua.edrpou import is_valid\nis_valid(x)',
            'from stdnum.ua.edrpou import validate as v\nv(x)',
            'from stdnum.ua.edrpou import is_valid as ok\nok(x)',
            'from stdnum.ua import edrpou\nedrpou.validate(x)',
            'from stdnum.ua import edrpou\nedrpou.is_valid(x)',
            'from stdnum.ua import edrpou as e\ne.validate(x)',
            'import stdnum.ua.edrpou\nstdnum.ua.edrpou.validate(x)',
            'import stdnum.ua.edrpou\nstdnum.ua.edrpou.is_valid(x)',
            'import stdnum.ua.edrpou as x\nx.validate(x)',
            'import stdnum\nstdnum.ua.edrpou.validate(x)',
            'import stdnum\nstdnum.ua.edrpou.is_valid(x)',
        ):
            with self.subTest(source=source):
                self.assertTrue(evidence(source))
        for source in (
            'validate(x)',
            'is_valid(x)',
            'x.validate(x)',
            'x.is_valid(x)',
            'import stdnum.ua\nstdnum.ua.edrpou.validate(x)',
            'import stdnum.ua\nstdnum.ua.edrpou.is_valid(x)',
            'from stdnum.ua import personalid\npersonalid.validate(x)',
            'from stdnum.ua import personalid\npersonalid.is_valid(x)',
            'from stdnum.ua import vat\nvat.validate(x)',
            'from stdnum.ua import vat\nvat.is_valid(x)',
            'from stdnum.ua import rnokpp\nrnokpp.validate(x)',
            'from stdnum.ua import rnokpp\nrnokpp.is_valid(x)',
            'import stdnum.ua.personalid\nstdnum.ua.personalid.validate(x)',
            'from stdnum.ua.edrpou import compact\ncompact(x)',
            'from stdnum.ua.edrpou import format\nformat(x)',
            'from stdnum.ua.edrpou import calc_check_digit\ncalc_check_digit(x)',
            'from stdnum.ua.edrpou import get_birth_date\nget_birth_date(x)',
            'from stdnum.ua import edrpou\nedrpou.compact(x)',
            'from stdnum.ua import edrpou\nedrpou.format(x)',
            'from stdnum.ua import edrpou\nedrpou.calc_check_digit(x)',
            'from stdnum.ua import edrpou\nedrpou.get_birth_date(x)',
            'from stdnum.ua.edrpou import validate\nvalidate = None\nvalidate(x)',
            'from stdnum.ua.edrpou import validate\ndef validate(x):\n    pass\nvalidate(x)',
            'from stdnum.ua.edrpou import validate\nclass validate:\n    pass\nvalidate(x)',
            'from stdnum.ua.edrpou import validate\n'
            'with open("f") as validate:\n    validate(x)',
            'from stdnum.ua import edrpou\nedrpou = None\nedrpou.validate(x)',
            'from stdnum.ua.edrpou import validate\nvalidate(x)\nvalidate = 1',
            'import stdnum.ua.edrpou\nstdnum.ua.edrpou.validate(x)\n'
            'def validate(x):\n    pass',
        ):
            with self.subTest(source=source):
                self.assertFalse(evidence(source))
        try:
            from stdnum.ua import edrpou
            from stdnum.exceptions import (
                InvalidChecksum,
                InvalidFormat,
                InvalidLength,
            )
        except ImportError:
            return
        # Docstring example, live.
        self.assertEqual(edrpou.validate('32855961'), VALID)
        self.assertTrue(edrpou.is_valid('32855961'))
        with self.assertRaises(InvalidChecksum):
            edrpou.validate('32855968')
        self.assertFalse(edrpou.is_valid('32855968'))
        # One valid number per first digit 0-9.
        first_digit_cases = (
            '00000000', '11111116', '22222221', '30000005', '40000006',
            '50000002', '60000006', '70000007', '80000008', '99999994',
        )
        for value in first_digit_cases:
            with self.subTest(value=value):
                self.assertTrue(edrpou.is_valid(value))
                self.assertEqual(edrpou.validate(value), value)
        for value in (
            VALID, '12345678', '30000005', '40000006', '50000002',
            '11111116', '22222221', '55555558', '99999994', '00000000',
            '00000035', '13585628', '60000006', '70000007', '80000008',
            '3285596 1', '328 55961', ' 32855961', '32855961 ',
            '32855961\t', '32855961\n', '32855961\u00a0', '\u00a032855961',
            '3285596\u20031', '3285596\u00a01', '3285596\u20091',
            '32855961\u2003', '32855961\u2009', FULLWIDTH,
        ):
            with self.subTest(value=value):
                self.assertTrue(edrpou.is_valid(value))
        self.assertTrue(edrpou.is_valid('3285596 1'))
        self.assertTrue(edrpou.is_valid('3285596\u20031'))
        self.assertTrue(edrpou.is_valid('3285596\u00a01'))
        self.assertTrue(edrpou.is_valid(FULLWIDTH))
        self.assertTrue(edrpou.is_valid('32855961\t'))
        self.assertTrue(edrpou.is_valid('32855961\n'))
        self.assertTrue(edrpou.is_valid('32855961 '))
        self.assertTrue(edrpou.is_valid('00000000'))
        self.assertTrue(edrpou.is_valid('13585628'))
        self.assertTrue(edrpou.is_valid('30000005'))
        for value in (
            WRONG_CHECK, '12345679', '22222222', '55555555', '1234567',
            '123456789', '', 'abc', '1234567X9', 'abcdefghi', '1234567X',
            '12345X78', '328-55961', '328.55961', '328:55961',
            '3285596\u20131', '3285596\u20141', '3285596\u22121',
            '3285596\uff0d1', '32855961\u200b', '32855961\x00',
            '32855961_', '32855961+', 'UA32855961', '3285596\t1', ARABIC,
        ):
            with self.subTest(value=value):
                self.assertFalse(edrpou.is_valid(value))
        self.assertFalse(edrpou.is_valid('32855968'))
        self.assertFalse(edrpou.is_valid('12345679'))
        self.assertFalse(edrpou.is_valid('22222222'))
        self.assertFalse(edrpou.is_valid('55555555'))
        self.assertFalse(edrpou.is_valid('1234567'))
        self.assertFalse(edrpou.is_valid('123456789'))
        self.assertFalse(edrpou.is_valid(''))
        self.assertFalse(edrpou.is_valid('abc'))
        self.assertFalse(edrpou.is_valid('1234567X9'))
        self.assertFalse(edrpou.is_valid('1234567X'))
        self.assertFalse(edrpou.is_valid('328-55961'))
        self.assertFalse(edrpou.is_valid('328.55961'))
        self.assertFalse(edrpou.is_valid('328:55961'))
        self.assertFalse(edrpou.is_valid('3285596\u20131'))
        self.assertFalse(edrpou.is_valid('32855961\u200b'))
        self.assertFalse(edrpou.is_valid('32855961\x00'))
        self.assertFalse(edrpou.is_valid('32855961_'))
        self.assertFalse(edrpou.is_valid('32855961+'))
        self.assertFalse(edrpou.is_valid('UA32855961'))
        self.assertFalse(edrpou.is_valid('3285596\t1'))
        self.assertFalse(edrpou.is_valid(ARABIC))
        for value in (None, 32855961, 32855961.0, b'32855961',
                      0, 1.5, True, {'a': 1}, ['13585627'], [1, 2, 3]):
            with self.subTest(value=value):
                self.assertFalse(edrpou.is_valid(value))
        for value in (['32855961'], ('32855961',),
                      {'32855961'}, {'32855961': 1}):
            with self.subTest(value=value):
                self.assertTrue(edrpou.is_valid(value))
        for value, expected in (
            (VALID, VALID), ('12345678', '12345678'),
            ('30000005', '30000005'), ('40000006', '40000006'),
            ('50000002', '50000002'), ('11111116', '11111116'),
            ('22222221', '22222221'), ('55555558', '55555558'),
            ('99999994', '99999994'), ('00000000', '00000000'),
            ('00000035', '00000035'), ('13585628', '13585628'),
            ('60000006', '60000006'), ('70000007', '70000007'),
            ('80000008', '80000008'),
        ):
            with self.subTest(value=value):
                self.assertEqual(edrpou.validate(value), expected)
        for value in ('3285596 1', '328 55961', ' 32855961', '32855961 ',
                      ' 32855961 ', '32855961\t', '32855961\n',
                      '32855961\u00a0', '3285596\u00a01', FULLWIDTH):
            with self.subTest(value=value):
                self.assertEqual(edrpou.validate(value), VALID)
        for value in ('32855968', '12345679', '22222222', '55555555'):
            with self.subTest(value=value):
                with self.assertRaises(InvalidChecksum):
                    edrpou.validate(value)
        for value in (
            '1234567', '123456789', '', 'abc', '1234567X9', 'abcdefghi',
            '328-55961', '328.55961', '328:55961', '3285596\u20131',
            '32855961\u200b', '32855961\x00', '32855961_', '32855961+',
            'UA32855961',
        ):
            with self.subTest(value=value):
                with self.assertRaises(InvalidLength):
                    edrpou.validate(value)
        for value in ('1234567X', '12345X78', ARABIC):
            with self.subTest(value=value):
                with self.assertRaises(InvalidFormat):
                    edrpou.validate(value)
        for value in (['32855961'], ('32855961',),
                      {'32855961'}, {'32855961': 1},
                      ['3', '2', '8', '5', '5', '9', '6', '1']):
            with self.subTest(value=value):
                self.assertEqual(edrpou.validate(value), VALID)
        with self.assertRaises(InvalidLength):
            edrpou.validate({'a': 1})
        with self.assertRaises(InvalidLength):
            edrpou.validate({'32855961': 1, 'x': 2})
        self.assertEqual(edrpou.validate(['13585628']), '13585628')
        with self.assertRaises(InvalidFormat):
            edrpou.validate([1, 2, 3])
        for value in (None, 32855961, 32855961.0, 0, 1.5, True,
                      b'32855961'):
            with self.subTest(value=value):
                with self.assertRaises(InvalidFormat):
                    edrpou.validate(value)
        for value, expected in (
            ('32855961', '32855961'), (' 32855961 ', '32855961'),
            ('\t32855961\n', '32855961'), ('3285596 1', '32855961'),
            ('328 55961', '32855961'), ('3285596\u20031', '32855961'),
            ('3285596\u00a01', '32855961'), ('32855968', '32855968'),
            ('328-55961', '328-55961'), ('3285596\u20131', '3285596-1'),
            ('UA32855961', 'UA32855961'), (FULLWIDTH, '32855961'),
        ):
            with self.subTest(value=value):
                self.assertEqual(edrpou.compact(value), expected)
        self.assertEqual(edrpou.compact(''), '')
        with self.assertRaises(InvalidFormat):
            edrpou.compact(None)
        for value, expected in (
            ('32855961', '32855961'), (' 32855961 ', '32855961'),
            ('32855968', '32855968'), ('', ''), ('123', '123'),
            ('3285596', '3285596'), ('123456789', '123456789'),
            ('3285596 1', '32855961'), ('328-55961', '328-55961'),
            (FULLWIDTH, '32855961'),
        ):
            with self.subTest(value=value):
                self.assertEqual(edrpou.format(value), expected)
        self.assertIsNot(edrpou.format, edrpou.compact)
        with self.assertRaises(InvalidFormat):
            edrpou.format(None)
        for base, digit in (
            ('1234567', '8'), ('3285596', '1'), ('3000000', '5'),
            ('0000003', '5'), ('1111111', '6'), ('0000000', '0'),
            ('4000000', '6'), ('5000000', '2'), ('9999999', '4'),
            ('1358562', '8'), ('123', '3'), ('32855961', '1'),
            ('32855969', '1'),
        ):
            with self.subTest(base=base):
                self.assertEqual(edrpou.calc_check_digit(base), digit)
        with self.assertRaises(IndexError):
            edrpou.calc_check_digit('')
        with self.assertRaises(ValueError):
            edrpou.calc_check_digit('abc')
        with self.assertRaises(TypeError):
            edrpou.calc_check_digit(None)
        self.assertEqual(
            sorted(n for n in dir(edrpou) if not n.startswith('_')),
            ['InvalidChecksum', 'InvalidComponent', 'InvalidFormat',
             'InvalidLength', 'ValidationError', 'annotations',
             'calc_check_digit', 'clean', 'compact', 'format', 'is_valid',
             'isdigits', 'validate'])
        from stdnum import exceptions
        self.assertTrue(issubclass(exceptions.InvalidLength,
                                   exceptions.ValidationError))
        self.assertTrue(issubclass(exceptions.InvalidChecksum,
                                   exceptions.ValidationError))
        self.assertTrue(issubclass(exceptions.InvalidFormat,
                                   exceptions.ValidationError))
        self.assertTrue(issubclass(exceptions.InvalidComponent,
                                   exceptions.ValidationError))
        self.assertTrue(issubclass(exceptions.ValidationError, ValueError))
        self.assertTrue(hasattr(edrpou, 'calc_check_digit'))
        for name in ('get_birth_date', 'get_gender', 'checksum', 'mask',
                     'split', 'to_isin', 'from_isin', 'get_check_digit',
                     'calc_check_digits'):
            with self.subTest(name=name):
                self.assertFalse(hasattr(edrpou, name))
        # Seeded run: 500/500 valid, all 10 check digits, bare-algorithm
        # pass counts, and the 20,000-base check-digit spread.
        from stdnum import damm, luhn, verhoeff

        numbers = seeded_edrpous(500)
        self.assertEqual(len(numbers), 500)
        self.assertTrue(all(edrpou.is_valid(value) for value in numbers))
        self.assertEqual(len(set(value[-1] for value in numbers)), 10)
        self.assertEqual(
            sum(1 for value in numbers if is_fallback(value[:7])), 50)
        self.assertEqual(
            sum(1 for value in numbers if verhoeff.is_valid(value)), 50)
        self.assertEqual(
            sum(1 for value in numbers if damm.is_valid(value)), 40)
        self.assertEqual(
            sum(1 for value in numbers if luhn.is_valid(value)), 47)
        self.assertTrue(verhoeff.is_valid(VALID))
        self.assertFalse(damm.is_valid(VALID))
        self.assertFalse(luhn.is_valid(VALID))
        spread = Counter(value[-1] for value in seeded_edrpous(20000))
        for digit in '0123456789':
            with self.subTest(digit=digit):
                self.assertTrue(1917 <= spread[digit] <= 2133)
        self.assertEqual(doctest.testmod(edrpou, optionflags=doctest.IGNORE_EXCEPTION_DETAIL).failed, 0)
        # No personalid/vat/rnokpp module; plain import binds nothing.
        with self.assertRaises(ImportError):
            from stdnum.ua import personalid  # noqa: F401
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module('stdnum.ua.personalid')
        with self.assertRaises(ImportError):
            from stdnum.ua import vat  # noqa: F401
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module('stdnum.ua.vat')
        with self.assertRaises(ImportError):
            from stdnum.ua import rnokpp  # noqa: F401
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module('stdnum.ua.rnokpp')
        from stdnum import ua

        self.assertEqual([n for n in dir(ua) if not n.startswith('_')],
                         ['edrpou'])
        result = subprocess.run(
            [sys.executable, '-c',
             'import stdnum.ua; print(hasattr(stdnum.ua, "edrpou"))'],
            text=True, capture_output=True)
        self.assertEqual(result.stdout.strip(), 'False')

    def test_generic_and_live_validators(self):
        for name in GENERIC_NAMES:
            with self.subTest(name=name):
                self.assertTrue(evidence('obj.' + name + '(x)'))
                self.assertTrue(evidence('from foo import ' + name + '\n'
                                         + name + '(x)'))
        for source in ('validate_edrpou(x)', 'is_valid_edrpou(x)',
                       'from stdnum.ua.edrpou import validate\n'
                       'validate_edrpou(x)'):
            with self.subTest(source=source):
                self.assertFalse(evidence(source))
        try:
            import validators
        except ImportError:
            return
        for name in ('edrpou', 'ua_edrpou', 'ukrainian_edrpou',
                     'edrpou_ua', 'ukraine_edrpou', 'ua', 'ukrainian'):
            with self.subTest(name=name):
                self.assertFalse(hasattr(validators, name))
        self.assertFalse([attr for attr in dir(validators)
                          if 'edrpou' in attr or 'ukrain' in attr])

    def test_not_evidence_and_live_idutils(self):
        for source in (
            'validate(x)', 'is_valid(x)', 'x.is_valid(x)',
            'import re\nre.match(x, y)', 'import re\nre.search(x, y)',
            'import re\nre.fullmatch(x, y)',
            'from stdnum.ua.edrpou import validate\nvalidate = None\nvalidate(x)',
            'from stdnum.ua.edrpou import validate\n'
            'with open("f") as validate:\n    validate(x)',
            'from stdnum.fi import hetu\nhetu.validate(x)',
            'from stdnum.fi import hetu\nhetu.is_valid(x)',
            'from stdnum.fi.hetu import _calc_checksum\n_calc_checksum(x)',
            'from stdnum.de import idnr\nidnr.validate(x)',
            'from stdnum.de.idnr import calc_check_digit\ncalc_check_digit(x)',
            'from stdnum.hr import oib\noib.validate(x)',
            'from stdnum.hr import oib\noib.is_valid(x)',
            'from stdnum.no import fodselsnummer\n'
            'fodselsnummer.validate(x)',
            'from stdnum.no import fodselsnummer\n'
            'fodselsnummer.is_valid(x)',
            'from stdnum.no.fodselsnummer import get_birth_date\n'
            'get_birth_date(x)',
            'from stdnum.no.fodselsnummer import get_gender\n'
            'get_gender(x)',
            'from stdnum.dk import cvr\ncvr.validate(x)',
            'from stdnum.dk import cvr\ncvr.is_valid(x)',
            'from stdnum.no import mva\nmva.validate(x)',
            'from stdnum.no import mva\nmva.is_valid(x)',
            'from stdnum.no import kontonr\nkontonr.validate(x)',
            'from stdnum.no import kontonr\nkontonr.is_valid(x)',
            'from stdnum.no import orgnr\norgnr.validate(x)',
            'from stdnum.no import orgnr\norgnr.is_valid(x)',
            'from stdnum import isin\nisin.validate(x)',
            'import validators\nvalidators.isin(x)',
            'from stdnum.pl import pesel\npesel.validate(x)',
            'from stdnum.fr import siren\nsiren.validate(x)',
            'from stdnum.nl import bsn\nbsn.validate(x)',
            'from stdnum.es import dni\ndni.validate(x)',
            'from stdnum import isni\nisni.validate(x)',
            'from stdnum.cn import ric\nric.validate(x)',
            'from stdnum import verhoeff\nverhoeff.is_valid(x)',
            'from stdnum import damm\ndamm.is_valid(x)',
            'from stdnum import luhn\nluhn.is_valid(x)',
            'from stdnum import gs1_128\ngs1_128.validate(x)',
            'from stdnum import ean\nean.validate(x)',
            'from idutils import is_pmid\nis_pmid(x)',
            'from idutils import is_ean\nis_ean(x)',
            'from idutils import is_handle\nis_handle(x)',
            'from idutils import is_rfc3987_iri\nis_rfc3987_iri(x)',
            'from validators import is_email\nis_email(x)',
            'from validators import is_url\nis_url(x)',
            'from validators import is_urn\nis_urn(x)',
            'from idutils import is_lsid\nis_lsid(x)',
            'import subprocess\nsubprocess.run(["edrpou-check", x])',
            '# validate edrpou\nx = 1',
            '"from stdnum.ua.edrpou import validate"',
            'from stdnum.ua.edrpou import validate\n'
            'import other\n'
            'other.validate(x)',
        ):
            with self.subTest(source=source):
                self.assertFalse(evidence(source))
        self.assertFalse(evidence('def broken(:\n  pass'))
        # Split-module evidence does not count: the import lives in one
        # file and the bare call in another, so neither file evidences.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.py').write_text(
                'from stdnum.ua.edrpou import validate\n')
            (root / 'b.py').write_text('validate(x)\n')
            self.assertFalse(audit(root)['production_evidence'])
            (root / 'b.py').write_text(
                'from stdnum.ua.edrpou import validate\nvalidate(x)\n')
            self.assertTrue(audit(root)['production_evidence'])
        try:
            import idutils
        except ImportError:
            return
        probes = (VALID, WRONG_CHECK, ALL_ZERO, SHORT)
        expected = (
            ('is_pmid', 'is_viaf'),
            ('is_ean', 'is_ean8', 'is_pmid', 'is_viaf'),
            ('is_ean', 'is_ean8', 'is_issn', 'is_pmid'),
            ('is_pmid', 'is_viaf'),
        )
        predicates = [attr for attr in dir(idutils)
                      if attr.startswith('is_')]
        self.assertEqual(len(predicates), 48)
        for probe, hits in zip(probes, expected):
            with self.subTest(probe=probe):
                found = [attr for attr in predicates
                         if getattr(idutils, attr)(probe)]
                self.assertEqual(sorted(found), sorted(hits))
                self.assertTrue(bool(idutils.is_pmid(probe)))
                self.assertFalse(bool(idutils.is_gnd(probe)))
        self.assertEqual(
            [idutils.detect_identifier_schemes(probe) for probe in probes],
            [['pmid'], ['ean8'], ['issn', 'ean8'], ['pmid']])
        for probe in probes:
            with self.subTest(probe=probe):
                self.assertEqual(idutils.normalize_pid(probe, 'edrpou'), probe)
                self.assertEqual(idutils.to_url(probe, 'edrpou'), '')
        self.assertFalse(hasattr(idutils, 'is_edrpou'))
        self.assertFalse(hasattr(idutils, 'is_ua_edrpou'))
        try:
            from stdnum.fi import hetu
            from stdnum.de import idnr
            from stdnum.hr import oib
            from stdnum.dk import cvr
            from stdnum import damm
        except ImportError:
            return
        for module in (hetu, idnr, oib):
            with self.subTest(module=module.__name__):
                self.assertFalse(module.is_valid(VALID))
                self.assertFalse(module.is_valid(SHORT))
        self.assertFalse(cvr.is_valid(VALID))
        self.assertTrue(cvr.is_valid('13585628'))
        self.assertTrue(cvr.is_valid(FIRST3))
        self.assertTrue(damm.is_valid(FIRST3))
        # Sibling sweep, targeted live assertions.
        sibling_cases = (
            ('ar.dni', 'valid', True), ('co.nit', 'valid', True),
            ('gr.vat', 'valid', True), ('gs1_128', 'valid', True),
            ('li.peid', 'valid', True), ('pe.cui', 'valid', True),
            ('ro.cf', 'valid', True), ('ro.cui', 'valid', True),
            ('verhoeff', 'valid', True),
            ('ar.dni', 'wrong', True), ('au.tfn', 'wrong', True),
            ('ean', 'wrong', True), ('gs1_128', 'wrong', True),
            ('li.peid', 'wrong', True), ('pe.cui', 'wrong', True),
            ('ar.dni', 'zero', True), ('au.tfn', 'zero', True),
            ('cl.rut', 'zero', True), ('co.nit', 'zero', True),
            ('damm', 'zero', True), ('ean', 'zero', True),
            ('fi.alv', 'zero', True), ('fi.ytunnus', 'zero', True),
            ('gr.vat', 'zero', True), ('gs1_128', 'zero', True),
            ('hu.anum', 'zero', True), ('issn', 'zero', True),
            ('lu.tva', 'zero', True), ('luhn', 'zero', True),
            ('me.pib', 'zero', True), ('pe.cui', 'zero', True),
            ('pt.cc', 'zero', True), ('py.ruc', 'zero', True),
            ('tw.ubn', 'zero', True),
            ('ar.dni', 'short', True), ('gs1_128', 'short', True),
            ('gt.nit', 'short', True), ('imo', 'short', True),
            ('li.peid', 'short', True), ('py.ruc', 'short', True),
            ('si.maticna', 'short', True),
            ('ar.dni', 'first3', True), ('cl.rut', 'first3', True),
            ('damm', 'first3', True), ('dk.cvr', 'first3', True),
            ('gs1_128', 'first3', True), ('li.peid', 'first3', True),
            ('nz.ird', 'first3', True), ('pe.cui', 'first3', True),
            ('ar.dni', 'fallback', True), ('cl.rut', 'fallback', True),
            ('cz.dic', 'fallback', True), ('fi.alv', 'fallback', True),
            ('fi.ytunnus', 'fallback', True),
            ('gs1_128', 'fallback', True), ('gt.nit', 'fallback', True),
            ('issn', 'fallback', True), ('me.pib', 'fallback', True),
            ('pe.cui', 'fallback', True), ('py.ruc', 'fallback', True),
            ('sm.coe', 'fallback', True),
        )
        probe_values = {'valid': VALID, 'wrong': WRONG_CHECK,
                        'zero': ALL_ZERO, 'short': SHORT, 'first3': FIRST3,
                        'fallback': FALLBACK}
        for module_name, probe_name, expected_value in sibling_cases:
            with self.subTest(module=module_name, probe=probe_name):
                module = importlib.import_module('stdnum.' + module_name)
                self.assertEqual(
                    bool(module.is_valid(probe_values[probe_name])),
                    expected_value)

    def test_cli(self):
        root = Path(__file__).resolve().parents[1]
        readme = (root / 'README.md').read_text(encoding='utf-8')
        # README prose self-audit, with the word-boundary matcher the
        # tool itself uses -- never raw substring counts, so the
        # plural "valid EDRPOUs" in the Verhoeff/Damm/Luhn sentences
        # is not the wording "valid edrpou".
        self.assertEqual(claims(prose(readme)), (False, False))
        prose_text = prose(readme)
        self.assertNotIn('ua-edrpou-validation-claim-audit', prose_text)
        self.assertNotIn('documented-edrpou-validation-claim-false', prose_text)
        self.assertNotIn('documented-no-edrpou-validation-claim-false',
                         prose_text)
        self.assertNotIn('the phrase', readme)
        self.assertNotIn('a tool that', readme)
        for phrase in PHRASE_HAZARDS:
            with self.subTest(phrase=phrase):
                self.assertIn('```\n' + phrase + '\n```', readme)
        self.assertEqual(
            readme.count('The bare wording above is deliberately an '
                         'EDRPOUVALIDATION wording'), 20)
        for term in TERM_HAZARDS:
            with self.subTest(term=term):
                self.assertIn('```\n' + term + '\n```', readme)
        self.assertEqual(
            readme.count('The wording above is deliberately NOT in the '
                         'wording lists'), 9)
        # The five ban-forced rewordings, and the NO-span block.
        self.assertIn('"check the number before filing"', readme)
        self.assertNotIn('"validate edrpou before filing"', prose_text)
        self.assertIn('A well-formed EDRPOU code says nothing about the '
                      'company beyond the code itself \u2014 no name, '
                      'address, or status is encoded, and the library '
                      'extracts nothing at all.', readme)
        self.assertIn("Verhoeff passes 50 of 500 well-formed EDRPOU codes "
                      "\u2014 a Verhoeff pass is never EDRPOU evidence, "
                      "and the docstring example '32855961' passes "
                      'Verhoeff.', readme)
        self.assertIn('Damm passes 40 of 500 and Luhn passes 47 of 500 '
                      'well-formed EDRPOU codes \u2014 a bare algorithm '
                      'pass is never EDRPOU evidence.', readme)
        self.assertIn('The tool never claims it judges EDRPOU codes '
                      'itself \u2014 it audits docs claims against code '
                      'evidence.', readme)
        self.assertIn('```\ndoes not validate edrpou\n```', readme)
        # CLI: --version, exit codes, --json, --ignore, finding IDs.
        result = subprocess.run(
            [sys.executable, '-m', 'ua_edrpou_validation_claim_audit',
             '--version'], text=True, capture_output=True, cwd=str(root))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), '0.1.0')
        result = subprocess.run(
            [sys.executable, '-m', 'ua_edrpou_validation_claim_audit',
             'audit', '/nonexistent-path-edrpou-audit'],
            text=True, capture_output=True, cwd=str(root))
        self.assertEqual(result.returncode, 1)
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            cmd = [sys.executable, '-m', 'ua_edrpou_validation_claim_audit',
                   'audit', directory, '--json']
            (repo / 'README.md').write_text('validate edrpou')
            result = subprocess.run(cmd, text=True, capture_output=True,
                                    cwd=str(root))
            self.assertEqual(result.returncode, 2)
            findings = json.loads(result.stdout)['findings']
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]['id'],
                             'documented-edrpou-validation-claim-false')
            self.assertEqual(findings[0]['severity'], 'HIGH')
            (repo / 'README.md').write_text('does not validate edrpou')
            (repo / 'code.py').write_text(
                'from stdnum.ua.edrpou import validate\nvalidate(x)')
            result = subprocess.run(cmd, text=True, capture_output=True,
                                    cwd=str(root))
            self.assertEqual(result.returncode, 2)
            findings = json.loads(result.stdout)['findings']
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]['id'],
                             'documented-no-edrpou-validation-claim-false')
            self.assertEqual(findings[0]['severity'], 'HIGH')
            result = subprocess.run(cmd + ['--ignore', 'code.py'],
                                    text=True, capture_output=True, cwd=str(root))
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)['findings'], [])
            # --ignore with a directory prefix: the only finding sits
            # under the ignored path, so the audit passes.
            (repo / 'code.py').unlink()
            (repo / 'src').mkdir()
            (repo / 'src' / 'code.py').write_text(
                'from stdnum.ua.edrpou import validate\nvalidate(x)')
            result = subprocess.run(cmd, text=True, capture_output=True,
                                    cwd=str(root))
            self.assertEqual(result.returncode, 2)
            result = subprocess.run(cmd + ['--ignore', 'src'],
                                    text=True, capture_output=True, cwd=str(root))
            self.assertEqual(result.returncode, 0)
            # Test-only evidence gives the MEDIUM variant.
            (repo / 'src').rename(repo / 'tests')
            (repo / 'tests' / 'code.py').rename(
                repo / 'tests' / 'test_code.py')
            result = subprocess.run(cmd, text=True, capture_output=True,
                                    cwd=str(root))
            self.assertEqual(result.returncode, 0)
            (repo / 'README.md').write_text('validate edrpou')
            result = subprocess.run(cmd, text=True, capture_output=True,
                                    cwd=str(root))
            findings = json.loads(result.stdout)['findings']
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]['id'],
                             'documented-edrpou-validation-claim-false')
            self.assertEqual(findings[0]['severity'], 'MEDIUM')
            result = subprocess.run(cmd + ['--fail-on', 'medium'],
                                    text=True, capture_output=True, cwd=str(root))
            self.assertEqual(result.returncode, 2)
        self.assertFalse(audit(root)['findings'])


if __name__ == '__main__':
    unittest.main()
