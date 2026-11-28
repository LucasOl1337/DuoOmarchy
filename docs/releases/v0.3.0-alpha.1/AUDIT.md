# Auditoria v0.3.0-alpha.1

A base oficial da linha alpha é `v0.2.0-alpha.1`, em `a82eddab6765ad76a41ffbf5ef45d368a059d102`. A branch remota `main` estava em `5f79f13fdf77df16092dc88c0840e896b4f0fcbd`. A revisão de código candidata é `9f7344c507bea2e3283ead29f875961e37eb4a32`, ancestral da tag que também inclui este pacote de notas. A base é ancestral da candidata. O remoto retornou uma única linha ativa sem PRs abertos e o checkout tinha uma única worktree.

## Entregas e evidências

| Resultado | Evidência | Situação |
| --- | --- | --- |
| Jogos com contas e monitores próprios | `src/duoomarchy.py`, `src/session.py` e controle dentro da segunda sessão. Os dois processos CS2 permaneceram ativos em cgroups distintos | Integrado. Verificado na estação física |
| Reserva e devolução da tela ao Station | Regras Hyprland temporárias, workspace dedicado e consulta ao Station na devolução | Integrado. Cobertura unitária e confirmação da saída reservada no PC |
| Configuração via terminal e roteamento de áudio | `src/configurator.py`, `src/manager.py` e roteamento por sessão no supervisor. Dois fluxos CS2 em saídas separadas no PipeWire | Integrado. Voz em partida não foi medida |
| Sensibilidade, exclusividade e reconexão do kit | Patches do Gamescope para a fila de entrada, portas USB, DPI dinâmico e encerramento | Integrado. Exclusividade e escala conferidas no PC. Hotplug depende de alias explícito |
| Mira lateral em CS2 com Wayland nativo | O mouse produziu X e Y e os eventos chegaram ao XWayland. A câmera permaneceu parada enquanto o jogo recebia cliques. O modo alternativo abriu em janela sem borda e respondeu a seis movimentos horizontais pelo Gamescope no treino local da Dust II | Integrado e ativado no perfil físico. A causa interna específica da falha de captura no cliente original não foi isolada |
| Atualização do caminho legado | `5f79f13`, `scripts/update-local.py` e testes das duas instalações | Integrado. Perfis locais e runtimes compilados ficaram fora do código publicado |

## Cobertura de sessões

| Harness | Fonte consultada | Cobertura |
| --- | --- | --- |
| Codex | Sessão de 28 de novembro de 2026 associada aos arquivos e comandos do DuoOmarchy | Confirmados diagnóstico em USB e XWayland, correção do CS2, teste no Gamescope, integração e publicação |
| Claude Code | Histórico local por projeto | Nenhuma sessão associada encontrada na fonte consultada |
| Hermes | Índice local de sessões | Uma referência histórica ao repositório em um registro de erro, sem evidência de contribuição à candidata |
| Grok CLI | Histórico local disponível | Nenhuma sessão associada encontrada na fonte consultada |
| Orca | Fontes locais disponíveis | Histórico da ferramenta indisponível |
| Pi | Fontes locais disponíveis | Diretório local de sessões indisponível |

Os arquivos pendentes do configurador e do Station foram revisados junto ao diff final. A autoria de todo o delta anterior não foi inferida de nomes em commits ou referências em históricos.

## Validação

- `python3 -m unittest discover -s tests -q` passou com 42 testes.
- `python3 -m compileall -q src scripts`, análise de sintaxe de cada script de build e `git diff --check` passaram.
- Seis patches foram aplicados em uma cópia limpa do Gamescope na revisão `17baf4abd1ab3353fb705e4d0d023f84e870f7e8`. A árvore resultante corresponde às fontes modificadas do build e o binário privado corresponde ao binário testado.
- O Gamescope normalizado entregou X e Y ao CS2 em Wayland. Os seis giros no treino local usaram a entrada de diagnóstico do compositor. A confirmação de funcionamento no kit físico foi relatada na conversa.
- As duas instâncias do CS2 e as duas rotas de áudio permaneceram ativas após o teste.
- O workflow `Tests` no GitHub valida a revisão publicada. O projeto distribui código-fonte. Migrations e deploy de serviços em nuvem não se aplicam.

## Limites

O teste de mira foi em uma estação AMD/NVIDIA e em treino local. O release não certifica outras GPUs, servidores, modos de partida ou anti-cheat. O modo Wayland do CS2 permanece opcional.
