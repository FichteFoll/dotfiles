# The following lines were added by compinstall

zstyle ':completion:*' completer _complete _ignored _approximate
zstyle ':completion:*' completions 1
zstyle ':completion:*' format 'Completing %d'
zstyle ':completion:*' glob 1
zstyle ':completion:*' group-name ''
zstyle ':completion:*' insert-unambiguous true
zstyle ':completion:*' list-prompt "%SAt %p: Hit TAB for more, or the character to insert%s"
zstyle ':completion:*' matcher-list '' 'm:{[:lower:]}={[:upper:]}' 'r:|[._-]=** r:|=**'
zstyle ':completion:*' max-errors 2
zstyle ':completion:*' menu select #=long
zstyle ':completion:*' prompt 'correct %e errors'
zstyle ':completion:*' select-prompt "%SScrolling active: current selection at %p/%l~%s"
zstyle ':completion:*' substitute 1
zstyle :compinstall filename '/home/fichte/.zshrc'

# autoload -Uz compinit
# compinit
# End of lines added by compinstall

# http://zshwiki.org/home/examples/compquickstart
zstyle ':completion:*:corrections'     format $'%{\e[0;31m%}%d (errors: %e)%{\e[0m%}'
zstyle ':completion:*:descriptions'    format $'%{\e[0;31m%}completing %B%d%b%{\e[0m%}'
# zstyle ':completion:*:descriptions' format "- %d -"
# zstyle ':completion:*:corrections' format "- %d - (errors %e})"
zstyle ':completion:*:default' list-prompt '%S%M matches%s'
# highlight current prefix and next characters to press
# http://www.smallbulb.net/2018/797-zsh-completion-with-visual-hints
zstyle -e ':completion:*:default' list-colors 'reply=("${PREFIX:+=(#bi)($PREFIX:t)(?)*==90=01}:${(s.:.)LS_COLORS}")'
zstyle ':completion:*:manuals' separate-sections true
zstyle ':completion:*:manuals.(^1*)' insert-sections true
zstyle ':completion:*' verbose yes
zstyle -e ':completion:*:approximate:*' max-errors 'reply=( $(( ($#PREFIX + $#SUFFIX) / 3 )) )'
zstyle ':completion::approximate*:*' prefix-needed false
zstyle ':completion:*:processes'       command 'ps -au$USER'

# complete manual by their section
zstyle ':completion:*:manuals'    separate-sections true
zstyle ':completion:*:manuals.*'  insert-sections   true
zstyle ':completion:*:man:*'      menu yes select

autoload -Uz compinit
compinit

# sync-asroot (`aurs` alias) completes packages from the local repos.
# After `--S` or `--B`, packages must be separated by a `--`.
_sync-asroot() {
    local -a preceding=( ${words[1,CURRENT-1]} )
    if (( ${preceding[(I)--]} )); then
        _aur_local_packages
        return
    fi
    local -i build_marker=${preceding[(I)--B]} sync_marker=${preceding[(I)--S]}
    if (( build_marker )); then
        _sync-asroot-section build $build_marker
        return
    fi
    if (( sync_marker )); then
        _sync-asroot-section sync $sync_marker
        return
    fi
    _arguments \
        '(-U --user)'{-U+,--user=}'[build as user]:user:_users' \
        '(-k --keep-going)'{-k+,--keep-going=}'[keep going until N failures]:N:' \
        '--S[following options only for aur sync]' \
        '--B[following options only for aur build]' \
        '--[packages follow]' \
        '*:package:_aur_local_packages'
}

# Complete the options of `aur $1` for the words following the marker at index $2.
# Delegates to aurutils' `_aur` with rewritten words,
# because its `_aur-sync` and `_aur-build` only exist after `_aur` ran once.
_sync-asroot-section() {
    local subcommand=$1 marker=$2 ret=1
    if [[ $PREFIX == -* ]]; then
        local -a separator=( '--:packages follow' )
        _describe -t separator separator separator && ret=0
    fi
    words=( aur $subcommand "${(@)words[marker+1,-1]}" )
    (( CURRENT -= marker - 2 ))
    _aur && ret=0
    return ret
}
compdef _sync-asroot sync-asroot
zstyle ':completion:*:*:sync-asroot:*:values' ignored-patterns '*-debug'

# Third-party packages for auto competions
# - zsh-autosuggestions: fish-like auto completions
# - git-flow-completion-git
sources=(/usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
         $HOME/zshrc/zsh-autosuggestions/zsh-autosuggestions.zsh
         /usr/share/git-flow/git-flow-completion.zsh)
for src in $sources; do
    [[ -e "$src" ]] && source "$src"
done
unset sources src
# ZSH_AUTOSUGGEST_USE_ASYNC=1
