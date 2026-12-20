import 'package:kazakh_affix/kazakh_affix.dart';
import 'package:test/test.dart';

void main() {
  test('dative follows the last sound', () {
    expect(KazakhAffix.dative('Арман'), 'Арманға');
    expect(KazakhAffix.dative('Әлия'), 'Әлияға');
    expect(KazakhAffix.dative('Серік'), 'Серікке');
    expect(KazakhAffix.dative('Мұрат'), 'Мұратқа');
    expect(KazakhAffix.dative('Әсел'), 'Әселге');
  });

  test('numbers are read aloud', () {
    expect(KazakhAffix.dative('7'), '7-ге');
    expect(KazakhAffix.dative('6'), '6-ға');
    expect(KazakhAffix.dative('4'), '4-ке');
    expect(KazakhAffix.ablative('10'), '10-нан');
    expect(KazakhAffix.ablative('100'), '100-ден');
    expect(KazakhAffix.dative('Player7'), 'Player7-ге');
  });

  test('Latin nicknames get a hyphen', () {
    expect(KazakhAffix.dative('Arman'), 'Arman-ға');
    expect(KazakhAffix.genitive('Kate'), 'Kate-нің');
  });

  test('other cases', () {
    expect(KazakhAffix.locative('Алматы'), 'Алматыда');
    expect(KazakhAffix.locative('Кітап'), 'Кітапта');
    expect(KazakhAffix.ablative('Астана'), 'Астанадан');
    expect(KazakhAffix.ablative('Қазақстан'), 'Қазақстаннан');
    expect(KazakhAffix.genitive('Астана'), 'Астананың');
    expect(KazakhAffix.genitive('Қазақстан'), 'Қазақстанның');
    expect(KazakhAffix.genitive('Кітап'), 'Кітаптың');
    expect(KazakhAffix.genitive('Көл'), 'Көлдің');
    expect(KazakhAffix.accusative('Астана'), 'Астананы');
    expect(KazakhAffix.accusative('Қазақстан'), 'Қазақстанды');
    expect(KazakhAffix.instrumental('Арман'), 'Арманмен');
    expect(KazakhAffix.instrumental('Қыз'), 'Қызбен');
    expect(KazakhAffix.instrumental('Кітап'), 'Кітаппен');
    expect(KazakhAffix.plural('Бала'), 'Балалар');
    expect(KazakhAffix.plural('Көл'), 'Көлдер');
    expect(KazakhAffix.plural('Кітап'), 'Кітаптар');
    expect(KazakhAffix.plural('Үй'), 'Үйлер');
  });
}
