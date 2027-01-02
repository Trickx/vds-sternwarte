Feature: Nur freigegebene Lights-Ordner

  # Mit LIGHTS_ROOT_FOLDERS zeigt die Ordnerauswahl im Wurzelordner nur die freigegebenen
  # Ordner; andere Pfade werden beim Anzeigen und beim Speichern einer Rückmeldung abgelehnt.
  Background:
    Given the following users are registered:
      | name | firstname | surname | email        | password  | group      |
      | joe  | Joe       | Tester  | joe@test.com | JoePass1! | user_group |
    And the lights share contains the folders:
      | path                             |
      | Astro-Aufnahmen12Zoll_2026/M 42  |
      | AstroAufnahmenTak160ED_2026      |
      | Privat                           |
    When I log in with the test client as "joe@test.com" with password "JoePass1!"

  @db
  Scenario: Ohne Einstellung sind alle Ordner sichtbar
    When I open the lights folder "/" with the test client
    Then the lights folder list shows exactly "Astro-Aufnahmen12Zoll_2026, AstroAufnahmenTak160ED_2026, Privat"

  @db
  Scenario: Im Wurzelordner nur die freigegebenen Ordner
    Given only the lights folders "Astro-Aufnahmen12Zoll_2026, AstroAufnahmenTak160ED_2026" are released
    When I open the lights folder "/" with the test client
    Then the lights folder list shows exactly "Astro-Aufnahmen12Zoll_2026, AstroAufnahmenTak160ED_2026"
    When I open the lights folder "Astro-Aufnahmen12Zoll_2026" with the test client
    Then the lights folder list shows exactly "M 42"

  @db
  Scenario: Ein nicht freigegebener Ordner wird abgelehnt
    Given only the lights folders "Astro-Aufnahmen12Zoll_2026" are released
    When I open the lights folder "Privat" with the test client
    Then the lights folder view shows the error "nicht freigegeben"

  @db
  Scenario: Prüfung beim Speichern einer Rückmeldung
    Given only the lights folders "Astro-Aufnahmen12Zoll_2026" are released
    Then the lights path "Astro-Aufnahmen12Zoll_2026/M 42/LIGHT" may be saved
    And the lights path "" may be saved
    And the lights path "Privat/M 42" may not be saved
