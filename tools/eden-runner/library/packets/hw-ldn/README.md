# Native Local Wireless console and Eden packet

Materialize only the current admitted TrainingRooms source and full 21-entry lineup. Use a private output directory for each mode.

| Mode | Required starting state | Recorded native effect |
| --- | --- | --- |
| `peer-host` | Muted owned Eden peer, exact game/bridge pins, admitted interface and stock Main | Native Local Wireless host Waiting, no guest and no pending request. |
| `rooms-list` | Admitted guest at stock Main | Native Rooms List and committed ownership. The row ends before Join. |
| `native-join` | Live exclusive peer already hosting alone and guest in the Rooms List | One bridge-qualified request, one bridge-qualified acceptance of this guest, and both sides in native Waiting with the same room identity and opposite roles. |
| `already-joined` | Same two native Waiting visits, both registered fighters visibly Ready | Native L+R launches the match on both devices. Each seat independently moves its own fighter, then both return Ready to the same room. |

Set `--hardware` when materializing against a console session. Every mode requests physical OBS split and markers on `sw` even when the controlled host row belongs to `peer`. The peer keeps its own native evidence. Both sources and their timings remain distinct. `already-joined` requires `--pair PAIR.json` with the two private screenshot profiles and distinct known fighter kinds. Materialization verifies SHA-256 and copies the necessary references under the packet’s private directory. The profiles must name positively identified native Ready and any explicitly supported result or return screens. An unknown panel never authorizes input.

`native-join` needs `--bridge-pin BRIDGE.json` and the same exact bridge NRO hash in `--pins CARD-PINS.json`. Its explicit pin receipt has exactly `commit` (40 lowercase hexadecimal digits) and `nro_sha256` (64 lowercase hexadecimal digits). The previous bridge release stays the default for the other modes. The newer Join provider is a separate Eden candidate. Physical installation requires its own operator authorization. An offline hardware-formatted packet provides no installation authority.

Pass each materialized `rows.json` to the canonical runner packet check or list it as a distinct `manifest` in the console session. Set `managed_peer: true` for `peer-host`, `native-join`, and `already-joined`. Keep the owned peer up across those packets. The guest must actually reach the Rooms List before Join, and both named players must reach native Ready before the paired test. Keep both windows past attract mode.

The coordinator supplies the live peer’s separately fenced bridge reader, verifies executable/source/plugin and exclusive claim before inputs, and shares the dispatch journal across packet attempts. The run may use one Join per native visit. An unknown prompt, expired or changed room identity, ownership change, ambiguous selected key, or timeout preserves the evidence and ends that attempt. Use the session’s configured qualified navigation for an expressly ordered Leave.

`catalog.json` enumerates executable effects and known gaps. Paired real-match effects require two devices. The native read reports the SDK roster alongside native Waiting state, roles and a cleared host request. The independently filtered applied-member counter and native local slot remain unavailable. A split file or a synthetic offline receipt is insufficient to grade a physical effect.
