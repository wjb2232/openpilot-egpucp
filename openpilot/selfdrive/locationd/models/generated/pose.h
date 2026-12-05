#pragma once
#include "rednose/helpers/ekf.h"
extern "C" {
void pose_update_4(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_update_10(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_update_13(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_update_14(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_err_fun(double *nom_x, double *delta_x, double *out_8557093784776090066);
void pose_inv_err_fun(double *nom_x, double *true_x, double *out_616659999730462983);
void pose_H_mod_fun(double *state, double *out_7239846316501355358);
void pose_f_fun(double *state, double dt, double *out_6021906953378961884);
void pose_F_fun(double *state, double dt, double *out_2561591818457753953);
void pose_h_4(double *state, double *unused, double *out_5153812126293465883);
void pose_H_4(double *state, double *unused, double *out_7932675678417247005);
void pose_h_10(double *state, double *unused, double *out_6947796463662514173);
void pose_H_10(double *state, double *unused, double *out_4560714003371089053);
void pose_h_13(double *state, double *unused, double *out_2986484344830126898);
void pose_H_13(double *state, double *unused, double *out_7301794569959971810);
void pose_h_14(double *state, double *unused, double *out_6840346735921613770);
void pose_H_14(double *state, double *unused, double *out_6550827538952820082);
void pose_predict(double *in_x, double *in_P, double *in_Q, double dt);
}