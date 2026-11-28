# DuoOmarchy v0.3.0-alpha.1

28 de novembro de 2026. Dois perfis Steam podem abrir o CS2 no mesmo PC, cada um com seu monitor, teclado, mouse e áudio. O configurador roda no terminal.

## Novidades

- **CS2 nas duas contas.** `duoomarchy cs2` solicita a abertura nos dois perfis Steam e aplica a resolução e o limite de FPS de cada um. O comando também está disponível como `jogarduo cs2` nas instalações legadas.
- **Configuração no terminal.** Use `duoomarchy configurar` para escolher o perfil e ajustar áudio, microfone, teclado, mouse, DPI, tela e desempenho. O gerenciador abre o mesmo menu.

## Melhorias

- **Áudio ao vivo.** Troque a saída e o microfone da segunda estação durante a sessão. O menu também ajusta volume, ganho e mudo. Esses três ajustes valem para todos que usam o mesmo dispositivo de áudio.
- **Sensibilidade ao vivo.** O Gamescope atualizado aplica a escala do mouse da segunda estação assim que você salva o DPI desejado. O DPI físico do dispositivo continua sendo definido no próprio mouse ou no utilitário dele.
- **Integração com o Station.** O Duo reserva a segunda tela em um workspace próprio enquanto estiver ativo e a devolve ao Station atual ao encerrar. A janela do jogo principal fica no monitor selecionado.

## Correções

- **Mira do CS2 no Linux.** Se a mira travar mesmo com o cursor respondendo no menu, a segunda estação pode abrir o CS2 em Wayland nativo. O jogo abre em janela sem borda dentro do Gamescope em tela cheia.
- **Reconexão do segundo kit.** O Gamescope pode reabrir dispositivos associados às mesmas portas USB após uma desconexão breve do receptor.

## Atualizar e usar

Consulte o [guia de instalação](https://github.com/LucasOl1337/DuoOmarchy/blob/v0.3.0-alpha.1/docs/INSTALL.md) para compilar o Gamescope privado. Na instalação legada `jogarduo`, encerre a estação antes de aplicar `python scripts/update-local.py`.

O modo Wayland do CS2 é opcional. Para ativar, coloque `"cs2_wayland": true` em `players[1]` no arquivo de configuração e reabra a estação. Cada pessoa mantém sua conta Steam e sua instalação do jogo.

## Validação e limites

42 testes locais passaram. O Gamescope privado foi validado com os seis patches aplicados sobre a revisão de origem. No teste físico, os dois CS2 abriram em 1440p a 165 Hz e 1080p a 144 Hz, com saídas de áudio distintas. O segundo jogo respondeu a giros consecutivos nos dois sentidos em treino local na Dust II. A versão segue experimental e a correção foi verificada em uma máquina AMD/NVIDIA.

[Comparar com a versão anterior](https://github.com/LucasOl1337/DuoOmarchy/compare/v0.2.0-alpha.1...v0.3.0-alpha.1)

![Notas da atualização](https://github.com/LucasOl1337/DuoOmarchy/releases/download/v0.3.0-alpha.1/v0.3.0-alpha.1-card.png)

[Auditoria e validações](https://github.com/LucasOl1337/DuoOmarchy/blob/v0.3.0-alpha.1/docs/releases/v0.3.0-alpha.1/AUDIT.md)
