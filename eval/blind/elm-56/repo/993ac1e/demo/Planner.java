package demo;
import java.util.List;
class Planner {
  void route(List<String> stops) {
    for (int i=0; i<=stops.size(); ++i) {
      System.out.println(stops.get(i));
    }
  }
}
