#include <cstdio>
#include <thread>

#include "gnss.hpp"
#include "lightddscom/lightddscom.hpp"

void forward_nav(const Gnss::GnssDataDet &data) {
  const auto &nav = data.nav_info();
  std::printf("BYD_GNSS %u %u %.15g %.15g %.15g %.9g %.9g %.9g %.9g %.9g "
              "%.9g %.9g %.9g %.9g %.9g %.9g %u %u %u %u %u %u %.9g\n",
              unsigned(nav.quality()), unsigned(nav.sat_num()),
              nav.lat(), nav.lon(), nav.hae(), nav.speed(), nav.heading(),
              nav.vel_n(), nav.vel_e(), nav.vel_u(), nav.e_acc(), nav.n_acc(), nav.u_acc(),
              nav.vel_e_acc(), nav.vel_n_acc(), nav.vel_u_acc(),
              unsigned(nav.year()), unsigned(nav.month()), unsigned(nav.day()),
              unsigned(nav.hour()), unsigned(nav.min()), unsigned(nav.msec()), nav.diff_age());
  std::fflush(stdout);
}

int main() {
  lightddscom::Subscriber<Gnss::GnssDataDet> subscriber("/idc/sensor/gnss/detection", 1);
  subscriber.regSampleHandler(forward_nav);
  for (;;) {
    std::this_thread::sleep_for(std::chrono::seconds(60));
  }
}
