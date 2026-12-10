/ ElichikaNativeMV: / { print; next }
/ (Unity *|AndroidRuntime): / && match($0, /java\.lang\.(ClassNotFoundException|NoSuchMethodError|NoClassDefFoundError): [[:alnum:]_.$]+/) {
  print substr($0, 1, 33) " " substr($0, RSTART, RLENGTH); next
}
/ (Unity *|AndroidRuntime): / && match($0, /(java\.[[:alnum:]_.$]+Exception|[[:alnum:]_]+Exception)(: [[:alnum:]_.$]+)?/) {
  print substr($0, 1, 33) " " substr($0, RSTART, RLENGTH); next
}
/ (Unity *|AudioTrack *): / && match($0, /(Unable|Failed|Cannot|Could not) (to )?(open|read|load|start|create|initialize) (the )?([Aa]sset[Bb]undle|[Ss]cene|[Pp]ack|[Aa]udio[Tt]rack|[Aa]sset)/) {
  print substr($0, 1, 33) " " substr($0, RSTART, RLENGTH)
}
