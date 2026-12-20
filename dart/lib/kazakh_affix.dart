/// Kazakh case and plural endings for values substituted at runtime.
///
/// A translation like `{name}-ға хабарлама жіберу` is wrong for half of all nicknames: the
/// ending follows the last sound of the word (Арман → Арманға, Әлия → Әлияға, Серік → Серікке,
/// Player7 → Player7-ге). Instead of gluing an ending to a placeholder in the ARB file, pass the
/// already inflected value:
///
/// ```dart
/// // intl_kk.arb: "messageToPlayer": "{player} хабарлама жіберу"
/// l10n.messageToPlayer(KazakhAffix.dative(nick));
/// ```
library;

enum KazakhCase {
  dative,
  locative,
  ablative,
  genitive,
  accusative,
  instrumental,
  plural
}

class KazakhAffix {
  static String dative(String word) => inflect(word, KazakhCase.dative);
  static String locative(String word) => inflect(word, KazakhCase.locative);
  static String ablative(String word) => inflect(word, KazakhCase.ablative);
  static String genitive(String word) => inflect(word, KazakhCase.genitive);
  static String accusative(String word) => inflect(word, KazakhCase.accusative);
  static String instrumental(String word) =>
      inflect(word, KazakhCase.instrumental);
  static String plural(String word) => inflect(word, KazakhCase.plural);

  /// The word with its ending. Latin nicknames and words ending in digits get a hyphen, as
  /// Kazakh spelling does for numbers and foreign names: Player7-ге, Arman-ға.
  static String inflect(String word, KazakhCase c) {
    final w = word.trim();
    if (w.isEmpty) return word;
    final sound = _lastSound(w);
    final ending = _ending(c, sound);
    final hyphen = RegExp(r'[0-9A-Za-z]$').hasMatch(w) ? '-' : '';
    return '$w$hyphen$ending';
  }

  /// Only the ending, for callers that render the word themselves.
  static String ending(String word, KazakhCase c) =>
      _ending(c, _lastSound(word.trim()));
}

enum _Kind { vowel, sonorant, lateral, voiced, nasal, voiceless }

class _Sound {
  const _Sound(this.front, this.kind);
  final bool front;
  final _Kind kind;
}

const _backVowels = 'аоұыуяёAOUYaouy';
const _frontVowels = 'әөүіеиэюEIÄÖÜeiäöü';
const _sonorants = 'рйуrwy';
const _laterals = 'лl';
const _voiced = 'зжzj';
const _nasals = 'мнңmn';

// How the last digit (or round number) is read aloud, which decides the ending of «7-ге».
const _numberWords = {
  '0': 'нөл',
  '1': 'бір',
  '2': 'екі',
  '3': 'үш',
  '4': 'төрт',
  '5': 'бес',
  '6': 'алты',
  '7': 'жеті',
  '8': 'сегіз',
  '9': 'тоғыз',
  '10': 'он',
  '20': 'жиырма',
  '30': 'отыз',
  '40': 'қырық',
  '50': 'елу',
  '60': 'алпыс',
  '70': 'жетпіс',
  '80': 'сексен',
  '90': 'тоқсан',
  '100': 'жүз',
  '1000': 'мың',
  '1000000': 'миллион',
};

String _spokenTail(String word) {
  final digits = RegExp(r'(\d+)$').firstMatch(word)?.group(1);
  if (digits == null) return word;
  final n = int.parse(
      digits.length > 9 ? digits.substring(digits.length - 9) : digits);
  if (n == 0) return _numberWords['0']!;
  if (n % 1000000 == 0) return _numberWords['1000000']!;
  if (n % 1000 == 0) return _numberWords['1000']!;
  if (n % 100 == 0) return _numberWords['100']!;
  if (n % 10 == 0) return _numberWords['${n % 100}']!;
  return _numberWords['${n % 10}']!;
}

_Sound _lastSound(String word) {
  final spoken = _spokenTail(word)
      .toLowerCase()
      .replaceAll(RegExp(r'[^a-zа-яёәғқңөұүһі]'), '');
  if (spoken.isEmpty) return const _Sound(false, _Kind.vowel);
  bool? front;
  for (final ch in spoken.split('').reversed) {
    if (_frontVowels.contains(ch)) {
      front = true;
      break;
    }
    if (_backVowels.contains(ch)) {
      front = false;
      break;
    }
  }
  final last = spoken[spoken.length - 1];
  final kind = _backVowels.contains(last) || _frontVowels.contains(last)
      ? _Kind.vowel
      : _nasals.contains(last)
          ? _Kind.nasal
          : _laterals.contains(last)
              ? _Kind.lateral
              : _sonorants.contains(last)
                  ? _Kind.sonorant
                  : _voiced.contains(last)
                      ? _Kind.voiced
                      : _Kind.voiceless;
  // «у» and «и» at the end are glides in Kazakh (тау, ми): treat them as sonorants.
  final glide = (last == 'у' || last == 'и') && spoken.length > 1;
  return _Sound(front ?? false, glide ? _Kind.sonorant : kind);
}

String _ending(KazakhCase c, _Sound s) {
  String pick(String back, String front) => s.front ? front : back;
  switch (c) {
    case KazakhCase.dative:
      return s.kind == _Kind.voiceless ? pick('қа', 'ке') : pick('ға', 'ге');
    case KazakhCase.locative:
      return s.kind == _Kind.voiceless ? pick('та', 'те') : pick('да', 'де');
    case KazakhCase.ablative:
      if (s.kind == _Kind.nasal) return pick('нан', 'нен');
      return s.kind == _Kind.voiceless
          ? pick('тан', 'тен')
          : pick('дан', 'ден');
    case KazakhCase.genitive:
      if (s.kind == _Kind.vowel || s.kind == _Kind.nasal)
        return pick('ның', 'нің');
      return s.kind == _Kind.voiceless
          ? pick('тың', 'тің')
          : pick('дың', 'дің');
    case KazakhCase.accusative:
      if (s.kind == _Kind.vowel) return pick('ны', 'ні');
      return s.kind == _Kind.voiceless ? pick('ты', 'ті') : pick('ды', 'ді');
    case KazakhCase.instrumental:
      if (s.kind == _Kind.voiced) return 'бен';
      return s.kind == _Kind.voiceless ? 'пен' : 'мен';
    case KazakhCase.plural:
      // Бала → балалар, үй → үйлер, but көл → көлдер, адам → адамдар.
      if (s.kind == _Kind.vowel || s.kind == _Kind.sonorant)
        return pick('лар', 'лер');
      return s.kind == _Kind.voiceless
          ? pick('тар', 'тер')
          : pick('дар', 'дер');
  }
}
