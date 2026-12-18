# Discord Activity Simulator

Aplicação simples em Python (com interface gráfica em `tkinter`) que simula o processo de um jogo ou aplicativo — nativo Linux, Windows/Proton (`.exe`) ou Windows nativo — para que o Discord detecte e exiba no seu perfil.

## Funcionalidades

- **Executável manual**: digite qualquer nome ou caminho relativo de executável (ex.: `MonsterHunterWilds.exe` ou `FortniteGame/Binaries/Win64/FortniteClient-Win64-Shipping.exe`) e clique em **Iniciar**.
- **Lista de aplicativos conhecidos**: já vem com jogos populares prontos para uso offline (Fortnite, Monster Hunter Wilds, Elden Ring, CS2, Cyberpunk 2077, Baldur's Gate 3, etc.).
- **Lista oficial completa do Discord**: clique em **Baixar lista completa do Discord** para consultar milhares de jogos diretamente na API pública do Discord (`applications/detectable`), com cache local.
- **Verificação automática na Steam**:
  - Antes de iniciar, consulta a API pública da Steam (`store.steampowered.com` + `api.steamcmd.net`) para verificar se o jogo existe na Steam e qual é a estrutura real de pasta (`installdir`) e executável.
  - Lê suas bibliotecas locais da Steam (`libraryfolders.vdf`, `appmanifest_<appid>.acf` e `steamapps/common/`):
    - **Se o jogo já estiver instalado**: exibe um aviso informando o AppID/pasta detectada e **não faz nada** (não cria pastas, não modifica arquivos e não inicia o executável dummy).
    - **Se o jogo existir na Steam e NÃO estiver instalado**: cria a estrutura temporária idêntica à do jogo real em `steamapps/common/<installdir>/...`, inicia o executável dummy e **remove a pasta temporária** automaticamente ao clicar em **Parar** ou fechar a janela.
    - **Se o jogo não existir na Steam** (ex.: Fortnite, VALORANT): executa na pasta temporária de cache do aplicativo.

---

## Download (executáveis prontos)

Baixe a versão já compilada na página de [Releases](https://github.com/gcpadua/DiscordActivitySimulator/releases) — não precisa instalar Python nem nenhuma dependência:

- **Linux (`x86_64`)**: `DiscordActivitySimulator-x86_64.AppImage`
  ```bash
  chmod +x DiscordActivitySimulator-x86_64.AppImage
  ./DiscordActivitySimulator-x86_64.AppImage
  ```
- **Windows (`x64`)**: `DiscordActivitySimulator-Windows-x64.exe` (basta executar com duplo clique).

---

## Como executar pelo código-fonte

Não é necessária nenhuma biblioteca Python externa (`pip`): o projeto usa apenas a biblioteca padrão do Python 3 + `tkinter`.

### Linux

Instale o pacote `tk` do sistema (caso ainda não tenha) e rode `app.py`:

```bash
# Arch / Manjaro / CachyOS
sudo pacman -S tk

# Ubuntu / Debian
sudo apt install python3-tk

# Fedora
sudo dnf install python3-tkinter
```

```bash
git clone https://github.com/gcpadua/DiscordActivitySimulator.git
cd DiscordActivitySimulator
python3 app.py
```

### Windows

Instale o [Python 3](https://www.python.org/downloads/) (marcando **Add Python to PATH** e **tcl/tk and IDLE**) e execute:

```powershell
git clone https://github.com/gcpadua/DiscordActivitySimulator.git
cd DiscordActivitySimulator
py -3 app.py
```

---

## Como compilar (build) a partir do código-fonte

O repositório já inclui scripts prontos para automatizar toda a compilação.

### Build para Linux (AppImage `x86_64`)

**Pré-requisitos:** `python3`, `tkinter` (`tk`), `gcc` (ou `cc`) e `curl`.

#### Usando o script automático (recomendado)

```bash
chmod +x buildAppimage.sh
./buildAppimage.sh
```

Para apagar automaticamente os diretórios temporários (`.build-tools/` e `.build-venv/`) após gerar o AppImage:

```bash
./buildAppimage.sh --clean
```

O executável final será gerado em:

```text
dist/DiscordActivitySimulator-x86_64.AppImage
```

#### Passo a passo manual (opcional)

1. Compile o binário mínimo `stub_bin` a partir do código C em `simulator.py` com `gcc -O2 -s`.
2. Crie um ambiente virtual e instale o PyInstaller:
   ```bash
   python3 -m venv .build-venv
   .build-venv/bin/pip install pyinstaller
   ```
3. Gere o pacote `--onedir` incluindo o `stub_bin`:
   ```bash
   .build-venv/bin/pyinstaller --noconfirm --clean --onedir --windowed \
     --name DiscordActivitySimulator --add-binary stub_bin:. app.py
   ```
4. Monte o `AppDir` (`AppRun`, `.desktop`, ícone `256x256` PNG) e empacote com o [`appimagetool`](https://github.com/AppImage/appimagetool/releases).

---

### Build para Windows (`.exe` `x64`)

**Pré-requisitos:** Windows 10/11 (64-bit) com [Python 3](https://www.python.org/downloads/) instalado (incluindo `pip` e `tcl/tk`).

#### Usando o script automático (recomendado)

Abra o **PowerShell** na pasta do projeto e execute:

```powershell
powershell -ExecutionPolicy Bypass -File .\buildExe.ps1
```

Para limpar os arquivos temporários de build automaticamente após a compilação:

```powershell
powershell -ExecutionPolicy Bypass -File .\buildExe.ps1 -Clean
```

O executável final será gerado em:

```text
dist\DiscordActivitySimulator-Windows-x64.exe
```

#### Passo a passo manual (opcional)

```powershell
py -3 -m venv .build-venv-win
.\.build-venv-win\Scripts\python.exe -m pip install pyinstaller
.\.build-venv-win\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name DiscordActivitySimulator-Windows-x64 app.py
```

---

## Como funciona tecnicamente

- **Linux / jogos Proton (`.exe`)**:
  - O Discord no Linux lê `/proc/<pid>/exe` e `/proc/<pid>/cmdline` e compara com sua base de executáveis conhecidos (tanto `linux` quanto `win32`).
  - O programa usa um binário ELF real e minúsculo (`stub_bin`, ~16 KB, 0% de CPU usando `pause()`), copiado para o caminho exato do executável alvo — inclusive terminando em `.exe`, já que o kernel Linux executa binários ELF independentemente da extensão.
  - No AppImage, o `stub_bin` já vai pré-compilado dentro do pacote.
- **Windows**:
  - O executável congelado copia a si mesmo para o caminho temporário do jogo alvo e executa em modo oculto (`--dummy` com `CREATE_NO_WINDOW`), sem precisar de compilador instalado.
  - Ao parar, encerra toda a árvore de processos (`taskkill /F /T`) e remove a pasta temporária com segurança.

## Observações sobre o Discord no Linux

- Ative **Configurações de Usuário → Privacidade de Atividade → Exibir atividade atual como mensagem de status** no Discord.
- **Discord via Flatpak**: o sandbox padrão do Flatpak bloqueia o acesso do Discord ao `/proc` do sistema. Para detecção automática de jogos no Linux, recomenda-se usar o pacote nativo do Discord da sua distribuição (`.deb`, `.rpm`, pacote Arch) ou clientes como Vesktop/arRPC.
