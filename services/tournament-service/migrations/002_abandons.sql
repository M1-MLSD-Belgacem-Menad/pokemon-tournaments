-- Tous les joueurs d'un tournoi sont enregistrés, pas seulement le top 16 (pour des winrates non biaisés par le seul top 16).
-- Un joueur qui abandonne n'a pas de place finale : placement devient facultatif (UNIQUE accepte plusieurs NULL).
ALTER TABLE standing MODIFY placement INT NULL
