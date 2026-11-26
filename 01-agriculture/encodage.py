from urllib.parse import quote_plus

mot_de_passe = "$c4KQr$.6ke*7wg"
mot_de_passe_encode = quote_plus(mot_de_passe)

print(mot_de_passe_encode)
# Résultat : Mon%40Pass%3A123%23
