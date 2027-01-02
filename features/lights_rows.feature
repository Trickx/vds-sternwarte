Feature: Aufnahmezeilen aus den Lights ausfüllen

  # In der Rückmeldung zählt die App die Lights des gewählten Ordners nach Filter
  # und Belichtungszeit (aus den Dateinamen) und füllt damit die Zeilen des Blocks.
  # Ohne gewählten Ordner sucht sie die Ordner der Nacht (Datum im Ordnernamen).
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
  Scenario: Den einzigen Ordner der Nacht mit dem Objektnamen direkt lesen
    Given the lights share has the files:
      | file                                                              |
      | Archiv/m-42_JT/NIGHT/LIGHT/x_NIGHT_21-54-07_180.00_L_0001.fits    |
      | Archiv/M421_JT/NIGHT/LIGHT/x_NIGHT_21-54-07_180.00_L_0001.fits    |
      | Archiv/M42_JT/MORNING/LIGHT/x_MORNING_21-54-07_180.00_L_0001.fits |
    When I login as "joe@test.com" with password "JoePass1!"
    And I search the lights of the night for "M 42" and "Testteleskop"
    Then the lights preview shows "Archiv/m-42_JT/NIGHT"
    And the lights preview shows the rows:
      | filter | filterset | count | seconds |
      | L      | L-1       | 1     | 180     |

  @db
  Scenario: Ein freigegebener Ordner, den es nicht mehr gibt, stört die Suche nicht
    Given the lights share has the files:
      | file                                                          |
      | Archiv/M42_JT/NIGHT/LIGHT/x_NIGHT_21-54-07_180.00_L_0001.fits |
      | Privat/M42_JT/NIGHT/LIGHT/x_NIGHT_21-54-07_180.00_L_0001.fits |
    And only the lights folders "Archiv, Entfernt" are released
    When I login as "joe@test.com" with password "JoePass1!"
    And I search the lights of the night for "M 42" and "Testteleskop"
    Then the lights preview shows "Archiv/M42_JT/NIGHT"
    And the lights preview shows the rows:
      | filter | filterset | count | seconds |
      | L      | L-1       | 1     | 180     |

  @db
  Scenario: Kein Ordner zur Nacht
    When I login as "joe@test.com" with password "JoePass1!"
    And I search the lights of the night for "M 42" and "Testteleskop"
    Then the lights preview shows "wurde kein Lights-Ordner gefunden"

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

  @db
  Scenario: Mehrere Ordner der Nacht im Browser auswählen, je Ordner ein Block
    Given the lights share has the files:
      | file                                                                   |
      | Archiv/M42_Feld1_JT/NIGHT/LIGHT/M 42_NIGHT_21-54-07_180.00_L_0001.fits |
      | Archiv/M42_Feld2_JT/NIGHT/LIGHT/M 42_NIGHT_22-54-07_300.00_L_0001.fits |
      | Archiv/M31_XY/NIGHT/LIGHT/M 31_NIGHT_23-54-07_60.00_L_0001.fits        |
    When I login in the browser as "joe@test.com" with password "JoePass1!"
    And I open the feedback of the last Antrag in the browser
    And I fill the first block from the preselected folders of the night in the browser
    And I complete the feedback in the browser
    Then the feedback of the last Antrag has the blocks:
      | block | panel | lights_path                | target | seconds |
      | 1     | 1     | Archiv/M42_Feld1_JT/NIGHT  | M 42   | 180     |
      | 2     | 2     | Archiv/M42_Feld2_JT/NIGHT  | M 42   | 300     |
