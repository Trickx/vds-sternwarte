Feature: Aufnahmezeilen aus den Lights ausfüllen

  # In der Rückmeldung zählt die App die Lights des gewählten Ordners nach Filter
  # und Belichtungszeit (aus den Dateinamen) und füllt damit die Zeilen des Blocks.
  # In Dateinamen steht NIGHT für die Nacht des Antrags (vorgestern), MORNING für den Tag danach.
  Background:
    Given the following users are registered:
      | name  | firstname | surname | email          | password    | group           |
      | joe   | Joe       | Tester  | joe@test.com   | JoePass1!   | user_group      |
      | paula | Paula     | Power   | paula@test.com | PaulaPass1! | poweruser_group |
    And the following observatories exist:
      | name  | site           | longitude | latitude  |
      | Hakos | Hakos, Namibia | 16.36667  | -23.23333 |
    And the observatory "Hakos" has the telescope "Testteleskop" with the filterset "L-1"
    And the telescope "Testteleskop" also has the filterset "Ha (6nm)"
    And the telescope "Testteleskop" also has the filterset "OIII (6nm)"
    And "joe@test.com" has an Antrag for "Hakos" on "today-2" with the blocks:
      | telescope    | object | ra    | dec   | count | seconds |
      | Testteleskop | M 42   | 83.82 | -5.39 | 10    | 90      |
    And the last Antrag is assigned to the poweruser "paula@test.com"
    And the lights share has the files:
      | file                                                                        |
      | Archiv/M42_JT/2026-05-06/LIGHT/M 42_2026-05-06_21-54-07_180.00_L_0001.fits   |
      | Archiv/M42_JT/2026-05-06/LIGHT/M 42_2026-05-07_01-10-00_180.00_L_0002.fits   |
      | Archiv/M42_JT/2026-05-06/LIGHT/M 42_Ha_2026-05-07_02-10-00_300.00_0003.fits  |
      | Archiv/M42_JT/2026-05-06/LIGHT/M 42_2026-05-07_02-20-00_60.00_OII_0004.fits  |
      | Archiv/M42_JT/2026-05-06/LIGHT/M 42_2026-05-07_02-30-00_30.00_XY_0006.fits   |
      | Archiv/M42_JT/2026-05-06/LIGHT/BAD_M 42_2026-05-07_01-15-00_180.00_L_0005.fits |
      | Archiv/M42_JT/2026-05-06/FLAT/FLAT_2026-05-07_05-15-00_1.00_L_0001.fits      |
      | Archiv/M42_JT/2026-05-08/LIGHT/M 42_2026-05-08_22-00-00_180.00_L_0001.fits   |

  @db
  Scenario: Lights einer Nacht nach Filter und Belichtungszeit zählen
    When I login as "joe@test.com" with password "JoePass1!"
    And I preview the lights of "Archiv/M42_JT/2026-05-06" for "Testteleskop"
    Then the lights preview shows the rows:
      | filter | filterset        | count | seconds |
      | L      | L-1              | 2     | 180     |
      | Ha     | Ha (6nm)         | 1     | 300     |
      | OII    | OIII (6nm)       | 1     | 60      |
      | XY     | nicht zugeordnet | 1     | 30      |
    And the lights preview shows "Nacht vom 06.05.2026"
    And the lights preview shows "weil aussortiert oder Kalibrierung (BAD, STACK, DARK, FLAT …): 1"

  @db
  Scenario: Nur Lights der Nacht zählen, nicht lesbare Dateien melden
    Given the lights share has the files:
      | file                                                             |
      | Archiv/M42_JT/LIGHT/M 42_NIGHT_21-54-07_180.00_L_0001.fits       |
      | Archiv/M42_JT/LIGHT/M 42_MORNING_01-10-00_180.00_L_0002.fits     |
      | Archiv/M42_JT/LIGHT/M 42_MORNING_21-10-00_180.00_L_0003.fits     |
      | Archiv/M42_JT/LIGHT/199349e7-2aee.fits                           |
      | Archiv/M42_JT/LIGHT/Dark Shark Nebula_NIGHT_22-10-00_60.00_L_0004.fits |
    When I login as "joe@test.com" with password "JoePass1!"
    And I preview the lights of the night in "Archiv/M42_JT" for "Testteleskop"
    Then the lights preview shows the rows:
      | filter | filterset | count | seconds |
      | L      | L-1       | 1     | 60      |
      | L      | L-1       | 2     | 180     |
    And the lights preview shows "weil aus einer anderen Nacht: 1"
    And the lights preview shows "kein Aufnahmezeitpunkt steht: 1"

  @db
  Scenario Outline: Teleskop des Antrags mit dem Lights-Ordner vergleichen
    Given the observatory "Hakos" has the telescope "<telescope>" with the filterset "L-1"
    And the lights share has the files:
      | file                                                                      |
      | <folder>/M42_JT/2026-05-06/M 42_2026-05-06_21-54-07_180.00_L_0001.fits    |
    When I login as "joe@test.com" with password "JoePass1!"
    And I preview the lights of "<folder>/M42_JT/2026-05-06" for "<telescope>"
    Then the lights preview <result> the telescope message

    Examples:
      | telescope               | folder                         | result     |
      | TS 12 Newton-Astrograph | Astro-Aufnahmen 12 Zoll Newton | hides      |
      | TS 12 Newton-Astrograph | AstroAufnahmenTak160ED_2026    | shows      |
      | Takahashi Epsilon 160ED | AstroAufnahmenTak160ED_2026    | hides      |
      | Takahashi Epsilon 160ED | Astro-Aufnahmen12Zoll_2026     | shows      |

  @db
  Scenario: Meldung bei unbekanntem Ordner und ohne Ordner
    When I login as "joe@test.com" with password "JoePass1!"
    And I preview the lights of "Archiv/fehlt" for "Testteleskop"
    Then the lights preview shows "nicht gefunden"
    When I preview the lights of "" for "Testteleskop"
    Then the lights preview shows "Bitte zuerst einen Lights-Ordner auswählen"

  @db
  Scenario: Zeilen im Browser übernehmen und Rückmeldung abschließen
    Given the lights share has the files:
      | file                                                              |
      | Archiv/M42_JT/NIGHT/LIGHT/M 42_NIGHT_21-54-07_180.00_L_0001.fits  |
      | Archiv/M42_JT/NIGHT/LIGHT/M 42_NIGHT_21-58-07_180.00_L_0002.fits  |
      | Archiv/M42_JT/NIGHT/LIGHT/M 42_Ha_NIGHT_22-10-00_300.00_0003.fits |
      | Archiv/M42_JT/NIGHT/LIGHT/M 42_NIGHT_22-20-00_60.00_OII_0004.fits |
      | Archiv/M42_JT/NIGHT/LIGHT/M 42_NIGHT_22-30-00_30.00_XY_0006.fits  |
    When I login in the browser as "joe@test.com" with password "JoePass1!"
    And I open the feedback of the last Antrag in the browser
    And I fill the first block from the lights folder "Archiv/M42_JT/NIGHT" in the browser
    And I complete the feedback in the browser
    Then the feedback of the last Antrag has the rows:
      | filterset | count | seconds |
      | L-1       | 2     | 180     |
      | Ha (6nm)  | 1     | 300     |
      | OIII (6nm) | 1    | 60      |
      | None      | 1     | 30      |
