#pragma once
#include "rednose/helpers/ekf.h"
extern "C" {
void car_update_25(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_24(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_30(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_26(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_27(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_29(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_28(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_31(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_err_fun(double *nom_x, double *delta_x, double *out_784624635222155929);
void car_inv_err_fun(double *nom_x, double *true_x, double *out_6168952338577136467);
void car_H_mod_fun(double *state, double *out_4871074907516882141);
void car_f_fun(double *state, double dt, double *out_2334452394761690041);
void car_F_fun(double *state, double dt, double *out_2847776395259589222);
void car_h_25(double *state, double *unused, double *out_7366104495763222884);
void car_H_25(double *state, double *unused, double *out_3479293491309946304);
void car_h_24(double *state, double *unused, double *out_3788525797114324466);
void car_H_24(double *state, double *unused, double *out_1253585707331077742);
void car_h_30(double *state, double *unused, double *out_4913525537975194429);
void car_H_30(double *state, double *unused, double *out_3437396850181670451);
void car_h_26(double *state, double *unused, double *out_88147729685651216);
void car_H_26(double *state, double *unused, double *out_2822439427199634400);
void car_h_27(double *state, double *unused, double *out_8452831144119687211);
void car_H_27(double *state, double *unused, double *out_1262633538381245540);
void car_h_29(double *state, double *unused, double *out_4815381615865664861);
void car_H_29(double *state, double *unused, double *out_3947628194496062635);
void car_h_28(double *state, double *unused, double *out_8826169128513722668);
void car_H_28(double *state, double *unused, double *out_1134770822573467939);
void car_h_31(double *state, double *unused, double *out_5915473103134339717);
void car_H_31(double *state, double *unused, double *out_3448647529432985876);
void car_predict(double *in_x, double *in_P, double *in_Q, double dt);
void car_set_mass(double x);
void car_set_rotational_inertia(double x);
void car_set_center_to_front(double x);
void car_set_center_to_rear(double x);
void car_set_stiffness_front(double x);
void car_set_stiffness_rear(double x);
}