import 'package:causeway_traffic/models/api_codes.dart';

// The fixed pairs of checkpoints (docs/ui_simplify_proposal.md, 5.3): each
// crossing has one checkpoint on the Singapore side and one on the Malaysian
// side. These are static mappings only, with no figures. The app uses them
// for the dropdown texts and the folded selection line. The order and the
// names of the legs on cards and charts come from the API answer.

/// The Singapore checkpoint of a crossing: CAUSEWAY -> WOODLANDS,
/// SECOND_LINK -> TUAS.
String sgCheckpointOf(String crossing) =>
    crossing == Crossings.secondLink ? 'TUAS' : 'WOODLANDS';

/// The Malaysian checkpoint of a crossing: CAUSEWAY -> JB_CIQ,
/// SECOND_LINK -> SECOND_LINK.
String myCheckpointOf(String crossing) =>
    crossing == Crossings.secondLink ? 'SECOND_LINK' : 'JB_CIQ';

/// The crossing a checkpoint belongs to (the reverse of the two functions
/// above, used to keep the two checkpoint dropdowns in step).
String crossingOfCheckpoint(String code) {
  switch (code) {
    case 'TUAS':
    case 'SECOND_LINK':
      return Crossings.secondLink;
    default:
      return Crossings.causeway;
  }
}

/// The Singapore-side checkpoints, in the order of the dropdown.
const List<String> kSgCheckpointCodes = ['WOODLANDS', 'TUAS'];

/// The Malaysian-side checkpoints, in the order of the dropdown.
const List<String> kMyCheckpointCodes = ['JB_CIQ', 'SECOND_LINK'];

/// The two checkpoint codes of a journey in travel order: the checkpoint of
/// the country you leave comes first. For the folded selection line only.
List<String> checkpointsInTravelOrder(String crossing, String direction) {
  final sg = sgCheckpointOf(crossing);
  final my = myCheckpointOf(crossing);
  return direction == Directions.myToSg ? [my, sg] : [sg, my];
}
