#include "pose.h"

namespace {
#define DIM 18
#define EDIM 18
#define MEDIM 18
typedef void (*Hfun)(double *, double *, double *);
const static double MAHA_THRESH_4 = 7.814727903251177;
const static double MAHA_THRESH_10 = 7.814727903251177;
const static double MAHA_THRESH_13 = 7.814727903251177;
const static double MAHA_THRESH_14 = 7.814727903251177;

/******************************************************************************
 *                      Code generated with SymPy 1.14.0                      *
 *                                                                            *
 *              See http://www.sympy.org/ for more information.               *
 *                                                                            *
 *                         This file is part of 'ekf'                         *
 ******************************************************************************/
void err_fun(double *nom_x, double *delta_x, double *out_8557093784776090066) {
   out_8557093784776090066[0] = delta_x[0] + nom_x[0];
   out_8557093784776090066[1] = delta_x[1] + nom_x[1];
   out_8557093784776090066[2] = delta_x[2] + nom_x[2];
   out_8557093784776090066[3] = delta_x[3] + nom_x[3];
   out_8557093784776090066[4] = delta_x[4] + nom_x[4];
   out_8557093784776090066[5] = delta_x[5] + nom_x[5];
   out_8557093784776090066[6] = delta_x[6] + nom_x[6];
   out_8557093784776090066[7] = delta_x[7] + nom_x[7];
   out_8557093784776090066[8] = delta_x[8] + nom_x[8];
   out_8557093784776090066[9] = delta_x[9] + nom_x[9];
   out_8557093784776090066[10] = delta_x[10] + nom_x[10];
   out_8557093784776090066[11] = delta_x[11] + nom_x[11];
   out_8557093784776090066[12] = delta_x[12] + nom_x[12];
   out_8557093784776090066[13] = delta_x[13] + nom_x[13];
   out_8557093784776090066[14] = delta_x[14] + nom_x[14];
   out_8557093784776090066[15] = delta_x[15] + nom_x[15];
   out_8557093784776090066[16] = delta_x[16] + nom_x[16];
   out_8557093784776090066[17] = delta_x[17] + nom_x[17];
}
void inv_err_fun(double *nom_x, double *true_x, double *out_616659999730462983) {
   out_616659999730462983[0] = -nom_x[0] + true_x[0];
   out_616659999730462983[1] = -nom_x[1] + true_x[1];
   out_616659999730462983[2] = -nom_x[2] + true_x[2];
   out_616659999730462983[3] = -nom_x[3] + true_x[3];
   out_616659999730462983[4] = -nom_x[4] + true_x[4];
   out_616659999730462983[5] = -nom_x[5] + true_x[5];
   out_616659999730462983[6] = -nom_x[6] + true_x[6];
   out_616659999730462983[7] = -nom_x[7] + true_x[7];
   out_616659999730462983[8] = -nom_x[8] + true_x[8];
   out_616659999730462983[9] = -nom_x[9] + true_x[9];
   out_616659999730462983[10] = -nom_x[10] + true_x[10];
   out_616659999730462983[11] = -nom_x[11] + true_x[11];
   out_616659999730462983[12] = -nom_x[12] + true_x[12];
   out_616659999730462983[13] = -nom_x[13] + true_x[13];
   out_616659999730462983[14] = -nom_x[14] + true_x[14];
   out_616659999730462983[15] = -nom_x[15] + true_x[15];
   out_616659999730462983[16] = -nom_x[16] + true_x[16];
   out_616659999730462983[17] = -nom_x[17] + true_x[17];
}
void H_mod_fun(double *state, double *out_7239846316501355358) {
   out_7239846316501355358[0] = 1.0;
   out_7239846316501355358[1] = 0.0;
   out_7239846316501355358[2] = 0.0;
   out_7239846316501355358[3] = 0.0;
   out_7239846316501355358[4] = 0.0;
   out_7239846316501355358[5] = 0.0;
   out_7239846316501355358[6] = 0.0;
   out_7239846316501355358[7] = 0.0;
   out_7239846316501355358[8] = 0.0;
   out_7239846316501355358[9] = 0.0;
   out_7239846316501355358[10] = 0.0;
   out_7239846316501355358[11] = 0.0;
   out_7239846316501355358[12] = 0.0;
   out_7239846316501355358[13] = 0.0;
   out_7239846316501355358[14] = 0.0;
   out_7239846316501355358[15] = 0.0;
   out_7239846316501355358[16] = 0.0;
   out_7239846316501355358[17] = 0.0;
   out_7239846316501355358[18] = 0.0;
   out_7239846316501355358[19] = 1.0;
   out_7239846316501355358[20] = 0.0;
   out_7239846316501355358[21] = 0.0;
   out_7239846316501355358[22] = 0.0;
   out_7239846316501355358[23] = 0.0;
   out_7239846316501355358[24] = 0.0;
   out_7239846316501355358[25] = 0.0;
   out_7239846316501355358[26] = 0.0;
   out_7239846316501355358[27] = 0.0;
   out_7239846316501355358[28] = 0.0;
   out_7239846316501355358[29] = 0.0;
   out_7239846316501355358[30] = 0.0;
   out_7239846316501355358[31] = 0.0;
   out_7239846316501355358[32] = 0.0;
   out_7239846316501355358[33] = 0.0;
   out_7239846316501355358[34] = 0.0;
   out_7239846316501355358[35] = 0.0;
   out_7239846316501355358[36] = 0.0;
   out_7239846316501355358[37] = 0.0;
   out_7239846316501355358[38] = 1.0;
   out_7239846316501355358[39] = 0.0;
   out_7239846316501355358[40] = 0.0;
   out_7239846316501355358[41] = 0.0;
   out_7239846316501355358[42] = 0.0;
   out_7239846316501355358[43] = 0.0;
   out_7239846316501355358[44] = 0.0;
   out_7239846316501355358[45] = 0.0;
   out_7239846316501355358[46] = 0.0;
   out_7239846316501355358[47] = 0.0;
   out_7239846316501355358[48] = 0.0;
   out_7239846316501355358[49] = 0.0;
   out_7239846316501355358[50] = 0.0;
   out_7239846316501355358[51] = 0.0;
   out_7239846316501355358[52] = 0.0;
   out_7239846316501355358[53] = 0.0;
   out_7239846316501355358[54] = 0.0;
   out_7239846316501355358[55] = 0.0;
   out_7239846316501355358[56] = 0.0;
   out_7239846316501355358[57] = 1.0;
   out_7239846316501355358[58] = 0.0;
   out_7239846316501355358[59] = 0.0;
   out_7239846316501355358[60] = 0.0;
   out_7239846316501355358[61] = 0.0;
   out_7239846316501355358[62] = 0.0;
   out_7239846316501355358[63] = 0.0;
   out_7239846316501355358[64] = 0.0;
   out_7239846316501355358[65] = 0.0;
   out_7239846316501355358[66] = 0.0;
   out_7239846316501355358[67] = 0.0;
   out_7239846316501355358[68] = 0.0;
   out_7239846316501355358[69] = 0.0;
   out_7239846316501355358[70] = 0.0;
   out_7239846316501355358[71] = 0.0;
   out_7239846316501355358[72] = 0.0;
   out_7239846316501355358[73] = 0.0;
   out_7239846316501355358[74] = 0.0;
   out_7239846316501355358[75] = 0.0;
   out_7239846316501355358[76] = 1.0;
   out_7239846316501355358[77] = 0.0;
   out_7239846316501355358[78] = 0.0;
   out_7239846316501355358[79] = 0.0;
   out_7239846316501355358[80] = 0.0;
   out_7239846316501355358[81] = 0.0;
   out_7239846316501355358[82] = 0.0;
   out_7239846316501355358[83] = 0.0;
   out_7239846316501355358[84] = 0.0;
   out_7239846316501355358[85] = 0.0;
   out_7239846316501355358[86] = 0.0;
   out_7239846316501355358[87] = 0.0;
   out_7239846316501355358[88] = 0.0;
   out_7239846316501355358[89] = 0.0;
   out_7239846316501355358[90] = 0.0;
   out_7239846316501355358[91] = 0.0;
   out_7239846316501355358[92] = 0.0;
   out_7239846316501355358[93] = 0.0;
   out_7239846316501355358[94] = 0.0;
   out_7239846316501355358[95] = 1.0;
   out_7239846316501355358[96] = 0.0;
   out_7239846316501355358[97] = 0.0;
   out_7239846316501355358[98] = 0.0;
   out_7239846316501355358[99] = 0.0;
   out_7239846316501355358[100] = 0.0;
   out_7239846316501355358[101] = 0.0;
   out_7239846316501355358[102] = 0.0;
   out_7239846316501355358[103] = 0.0;
   out_7239846316501355358[104] = 0.0;
   out_7239846316501355358[105] = 0.0;
   out_7239846316501355358[106] = 0.0;
   out_7239846316501355358[107] = 0.0;
   out_7239846316501355358[108] = 0.0;
   out_7239846316501355358[109] = 0.0;
   out_7239846316501355358[110] = 0.0;
   out_7239846316501355358[111] = 0.0;
   out_7239846316501355358[112] = 0.0;
   out_7239846316501355358[113] = 0.0;
   out_7239846316501355358[114] = 1.0;
   out_7239846316501355358[115] = 0.0;
   out_7239846316501355358[116] = 0.0;
   out_7239846316501355358[117] = 0.0;
   out_7239846316501355358[118] = 0.0;
   out_7239846316501355358[119] = 0.0;
   out_7239846316501355358[120] = 0.0;
   out_7239846316501355358[121] = 0.0;
   out_7239846316501355358[122] = 0.0;
   out_7239846316501355358[123] = 0.0;
   out_7239846316501355358[124] = 0.0;
   out_7239846316501355358[125] = 0.0;
   out_7239846316501355358[126] = 0.0;
   out_7239846316501355358[127] = 0.0;
   out_7239846316501355358[128] = 0.0;
   out_7239846316501355358[129] = 0.0;
   out_7239846316501355358[130] = 0.0;
   out_7239846316501355358[131] = 0.0;
   out_7239846316501355358[132] = 0.0;
   out_7239846316501355358[133] = 1.0;
   out_7239846316501355358[134] = 0.0;
   out_7239846316501355358[135] = 0.0;
   out_7239846316501355358[136] = 0.0;
   out_7239846316501355358[137] = 0.0;
   out_7239846316501355358[138] = 0.0;
   out_7239846316501355358[139] = 0.0;
   out_7239846316501355358[140] = 0.0;
   out_7239846316501355358[141] = 0.0;
   out_7239846316501355358[142] = 0.0;
   out_7239846316501355358[143] = 0.0;
   out_7239846316501355358[144] = 0.0;
   out_7239846316501355358[145] = 0.0;
   out_7239846316501355358[146] = 0.0;
   out_7239846316501355358[147] = 0.0;
   out_7239846316501355358[148] = 0.0;
   out_7239846316501355358[149] = 0.0;
   out_7239846316501355358[150] = 0.0;
   out_7239846316501355358[151] = 0.0;
   out_7239846316501355358[152] = 1.0;
   out_7239846316501355358[153] = 0.0;
   out_7239846316501355358[154] = 0.0;
   out_7239846316501355358[155] = 0.0;
   out_7239846316501355358[156] = 0.0;
   out_7239846316501355358[157] = 0.0;
   out_7239846316501355358[158] = 0.0;
   out_7239846316501355358[159] = 0.0;
   out_7239846316501355358[160] = 0.0;
   out_7239846316501355358[161] = 0.0;
   out_7239846316501355358[162] = 0.0;
   out_7239846316501355358[163] = 0.0;
   out_7239846316501355358[164] = 0.0;
   out_7239846316501355358[165] = 0.0;
   out_7239846316501355358[166] = 0.0;
   out_7239846316501355358[167] = 0.0;
   out_7239846316501355358[168] = 0.0;
   out_7239846316501355358[169] = 0.0;
   out_7239846316501355358[170] = 0.0;
   out_7239846316501355358[171] = 1.0;
   out_7239846316501355358[172] = 0.0;
   out_7239846316501355358[173] = 0.0;
   out_7239846316501355358[174] = 0.0;
   out_7239846316501355358[175] = 0.0;
   out_7239846316501355358[176] = 0.0;
   out_7239846316501355358[177] = 0.0;
   out_7239846316501355358[178] = 0.0;
   out_7239846316501355358[179] = 0.0;
   out_7239846316501355358[180] = 0.0;
   out_7239846316501355358[181] = 0.0;
   out_7239846316501355358[182] = 0.0;
   out_7239846316501355358[183] = 0.0;
   out_7239846316501355358[184] = 0.0;
   out_7239846316501355358[185] = 0.0;
   out_7239846316501355358[186] = 0.0;
   out_7239846316501355358[187] = 0.0;
   out_7239846316501355358[188] = 0.0;
   out_7239846316501355358[189] = 0.0;
   out_7239846316501355358[190] = 1.0;
   out_7239846316501355358[191] = 0.0;
   out_7239846316501355358[192] = 0.0;
   out_7239846316501355358[193] = 0.0;
   out_7239846316501355358[194] = 0.0;
   out_7239846316501355358[195] = 0.0;
   out_7239846316501355358[196] = 0.0;
   out_7239846316501355358[197] = 0.0;
   out_7239846316501355358[198] = 0.0;
   out_7239846316501355358[199] = 0.0;
   out_7239846316501355358[200] = 0.0;
   out_7239846316501355358[201] = 0.0;
   out_7239846316501355358[202] = 0.0;
   out_7239846316501355358[203] = 0.0;
   out_7239846316501355358[204] = 0.0;
   out_7239846316501355358[205] = 0.0;
   out_7239846316501355358[206] = 0.0;
   out_7239846316501355358[207] = 0.0;
   out_7239846316501355358[208] = 0.0;
   out_7239846316501355358[209] = 1.0;
   out_7239846316501355358[210] = 0.0;
   out_7239846316501355358[211] = 0.0;
   out_7239846316501355358[212] = 0.0;
   out_7239846316501355358[213] = 0.0;
   out_7239846316501355358[214] = 0.0;
   out_7239846316501355358[215] = 0.0;
   out_7239846316501355358[216] = 0.0;
   out_7239846316501355358[217] = 0.0;
   out_7239846316501355358[218] = 0.0;
   out_7239846316501355358[219] = 0.0;
   out_7239846316501355358[220] = 0.0;
   out_7239846316501355358[221] = 0.0;
   out_7239846316501355358[222] = 0.0;
   out_7239846316501355358[223] = 0.0;
   out_7239846316501355358[224] = 0.0;
   out_7239846316501355358[225] = 0.0;
   out_7239846316501355358[226] = 0.0;
   out_7239846316501355358[227] = 0.0;
   out_7239846316501355358[228] = 1.0;
   out_7239846316501355358[229] = 0.0;
   out_7239846316501355358[230] = 0.0;
   out_7239846316501355358[231] = 0.0;
   out_7239846316501355358[232] = 0.0;
   out_7239846316501355358[233] = 0.0;
   out_7239846316501355358[234] = 0.0;
   out_7239846316501355358[235] = 0.0;
   out_7239846316501355358[236] = 0.0;
   out_7239846316501355358[237] = 0.0;
   out_7239846316501355358[238] = 0.0;
   out_7239846316501355358[239] = 0.0;
   out_7239846316501355358[240] = 0.0;
   out_7239846316501355358[241] = 0.0;
   out_7239846316501355358[242] = 0.0;
   out_7239846316501355358[243] = 0.0;
   out_7239846316501355358[244] = 0.0;
   out_7239846316501355358[245] = 0.0;
   out_7239846316501355358[246] = 0.0;
   out_7239846316501355358[247] = 1.0;
   out_7239846316501355358[248] = 0.0;
   out_7239846316501355358[249] = 0.0;
   out_7239846316501355358[250] = 0.0;
   out_7239846316501355358[251] = 0.0;
   out_7239846316501355358[252] = 0.0;
   out_7239846316501355358[253] = 0.0;
   out_7239846316501355358[254] = 0.0;
   out_7239846316501355358[255] = 0.0;
   out_7239846316501355358[256] = 0.0;
   out_7239846316501355358[257] = 0.0;
   out_7239846316501355358[258] = 0.0;
   out_7239846316501355358[259] = 0.0;
   out_7239846316501355358[260] = 0.0;
   out_7239846316501355358[261] = 0.0;
   out_7239846316501355358[262] = 0.0;
   out_7239846316501355358[263] = 0.0;
   out_7239846316501355358[264] = 0.0;
   out_7239846316501355358[265] = 0.0;
   out_7239846316501355358[266] = 1.0;
   out_7239846316501355358[267] = 0.0;
   out_7239846316501355358[268] = 0.0;
   out_7239846316501355358[269] = 0.0;
   out_7239846316501355358[270] = 0.0;
   out_7239846316501355358[271] = 0.0;
   out_7239846316501355358[272] = 0.0;
   out_7239846316501355358[273] = 0.0;
   out_7239846316501355358[274] = 0.0;
   out_7239846316501355358[275] = 0.0;
   out_7239846316501355358[276] = 0.0;
   out_7239846316501355358[277] = 0.0;
   out_7239846316501355358[278] = 0.0;
   out_7239846316501355358[279] = 0.0;
   out_7239846316501355358[280] = 0.0;
   out_7239846316501355358[281] = 0.0;
   out_7239846316501355358[282] = 0.0;
   out_7239846316501355358[283] = 0.0;
   out_7239846316501355358[284] = 0.0;
   out_7239846316501355358[285] = 1.0;
   out_7239846316501355358[286] = 0.0;
   out_7239846316501355358[287] = 0.0;
   out_7239846316501355358[288] = 0.0;
   out_7239846316501355358[289] = 0.0;
   out_7239846316501355358[290] = 0.0;
   out_7239846316501355358[291] = 0.0;
   out_7239846316501355358[292] = 0.0;
   out_7239846316501355358[293] = 0.0;
   out_7239846316501355358[294] = 0.0;
   out_7239846316501355358[295] = 0.0;
   out_7239846316501355358[296] = 0.0;
   out_7239846316501355358[297] = 0.0;
   out_7239846316501355358[298] = 0.0;
   out_7239846316501355358[299] = 0.0;
   out_7239846316501355358[300] = 0.0;
   out_7239846316501355358[301] = 0.0;
   out_7239846316501355358[302] = 0.0;
   out_7239846316501355358[303] = 0.0;
   out_7239846316501355358[304] = 1.0;
   out_7239846316501355358[305] = 0.0;
   out_7239846316501355358[306] = 0.0;
   out_7239846316501355358[307] = 0.0;
   out_7239846316501355358[308] = 0.0;
   out_7239846316501355358[309] = 0.0;
   out_7239846316501355358[310] = 0.0;
   out_7239846316501355358[311] = 0.0;
   out_7239846316501355358[312] = 0.0;
   out_7239846316501355358[313] = 0.0;
   out_7239846316501355358[314] = 0.0;
   out_7239846316501355358[315] = 0.0;
   out_7239846316501355358[316] = 0.0;
   out_7239846316501355358[317] = 0.0;
   out_7239846316501355358[318] = 0.0;
   out_7239846316501355358[319] = 0.0;
   out_7239846316501355358[320] = 0.0;
   out_7239846316501355358[321] = 0.0;
   out_7239846316501355358[322] = 0.0;
   out_7239846316501355358[323] = 1.0;
}
void f_fun(double *state, double dt, double *out_6021906953378961884) {
   out_6021906953378961884[0] = atan2((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), -(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]));
   out_6021906953378961884[1] = asin(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]));
   out_6021906953378961884[2] = atan2(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), -(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]));
   out_6021906953378961884[3] = dt*state[12] + state[3];
   out_6021906953378961884[4] = dt*state[13] + state[4];
   out_6021906953378961884[5] = dt*state[14] + state[5];
   out_6021906953378961884[6] = state[6];
   out_6021906953378961884[7] = state[7];
   out_6021906953378961884[8] = state[8];
   out_6021906953378961884[9] = state[9];
   out_6021906953378961884[10] = state[10];
   out_6021906953378961884[11] = state[11];
   out_6021906953378961884[12] = state[12];
   out_6021906953378961884[13] = state[13];
   out_6021906953378961884[14] = state[14];
   out_6021906953378961884[15] = state[15];
   out_6021906953378961884[16] = state[16];
   out_6021906953378961884[17] = state[17];
}
void F_fun(double *state, double dt, double *out_2561591818457753953) {
   out_2561591818457753953[0] = ((-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*cos(state[0])*cos(state[1]) - sin(state[0])*cos(dt*state[6])*cos(dt*state[7])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + ((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*cos(state[0])*cos(state[1]) - sin(dt*state[6])*sin(state[0])*cos(dt*state[7])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_2561591818457753953[1] = ((-sin(dt*state[6])*sin(dt*state[8]) - sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*cos(state[1]) - (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*sin(state[1]) - sin(state[1])*cos(dt*state[6])*cos(dt*state[7])*cos(state[0]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + (-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*sin(state[1]) + (-sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) + sin(dt*state[8])*cos(dt*state[6]))*cos(state[1]) - sin(dt*state[6])*sin(state[1])*cos(dt*state[7])*cos(state[0]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_2561591818457753953[2] = 0;
   out_2561591818457753953[3] = 0;
   out_2561591818457753953[4] = 0;
   out_2561591818457753953[5] = 0;
   out_2561591818457753953[6] = (-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(dt*cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]) + (-dt*sin(dt*state[6])*sin(dt*state[8]) - dt*sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-dt*sin(dt*state[6])*cos(dt*state[8]) + dt*sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + (-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-dt*sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]) + (-dt*sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) - dt*cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (dt*sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_2561591818457753953[7] = (-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-dt*sin(dt*state[6])*sin(dt*state[7])*cos(state[0])*cos(state[1]) + dt*sin(dt*state[6])*sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) - dt*sin(dt*state[6])*sin(state[1])*cos(dt*state[7])*cos(dt*state[8]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + (-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-dt*sin(dt*state[7])*cos(dt*state[6])*cos(state[0])*cos(state[1]) + dt*sin(dt*state[8])*sin(state[0])*cos(dt*state[6])*cos(dt*state[7])*cos(state[1]) - dt*sin(state[1])*cos(dt*state[6])*cos(dt*state[7])*cos(dt*state[8]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_2561591818457753953[8] = ((dt*sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + dt*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (dt*sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + ((dt*sin(dt*state[6])*sin(dt*state[8]) + dt*sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (-dt*sin(dt*state[6])*cos(dt*state[8]) + dt*sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_2561591818457753953[9] = 0;
   out_2561591818457753953[10] = 0;
   out_2561591818457753953[11] = 0;
   out_2561591818457753953[12] = 0;
   out_2561591818457753953[13] = 0;
   out_2561591818457753953[14] = 0;
   out_2561591818457753953[15] = 0;
   out_2561591818457753953[16] = 0;
   out_2561591818457753953[17] = 0;
   out_2561591818457753953[18] = (-sin(dt*state[7])*sin(state[0])*cos(state[1]) - sin(dt*state[8])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_2561591818457753953[19] = (-sin(dt*state[7])*sin(state[1])*cos(state[0]) + sin(dt*state[8])*sin(state[0])*sin(state[1])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_2561591818457753953[20] = 0;
   out_2561591818457753953[21] = 0;
   out_2561591818457753953[22] = 0;
   out_2561591818457753953[23] = 0;
   out_2561591818457753953[24] = 0;
   out_2561591818457753953[25] = (dt*sin(dt*state[7])*sin(dt*state[8])*sin(state[0])*cos(state[1]) - dt*sin(dt*state[7])*sin(state[1])*cos(dt*state[8]) + dt*cos(dt*state[7])*cos(state[0])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_2561591818457753953[26] = (-dt*sin(dt*state[8])*sin(state[1])*cos(dt*state[7]) - dt*sin(state[0])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_2561591818457753953[27] = 0;
   out_2561591818457753953[28] = 0;
   out_2561591818457753953[29] = 0;
   out_2561591818457753953[30] = 0;
   out_2561591818457753953[31] = 0;
   out_2561591818457753953[32] = 0;
   out_2561591818457753953[33] = 0;
   out_2561591818457753953[34] = 0;
   out_2561591818457753953[35] = 0;
   out_2561591818457753953[36] = ((sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[7]))*((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[7]))*(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_2561591818457753953[37] = (-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))*(-sin(dt*state[7])*sin(state[2])*cos(state[0])*cos(state[1]) + sin(dt*state[8])*sin(state[0])*sin(state[2])*cos(dt*state[7])*cos(state[1]) - sin(state[1])*sin(state[2])*cos(dt*state[7])*cos(dt*state[8]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))*(-sin(dt*state[7])*cos(state[0])*cos(state[1])*cos(state[2]) + sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1])*cos(state[2]) - sin(state[1])*cos(dt*state[7])*cos(dt*state[8])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_2561591818457753953[38] = ((-sin(state[0])*sin(state[2]) - sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))*(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (-sin(state[0])*sin(state[1])*sin(state[2]) - cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))*((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_2561591818457753953[39] = 0;
   out_2561591818457753953[40] = 0;
   out_2561591818457753953[41] = 0;
   out_2561591818457753953[42] = 0;
   out_2561591818457753953[43] = (-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))*(dt*(sin(state[0])*cos(state[2]) - sin(state[1])*sin(state[2])*cos(state[0]))*cos(dt*state[7]) - dt*(sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[7])*sin(dt*state[8]) - dt*sin(dt*state[7])*sin(state[2])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))*(dt*(-sin(state[0])*sin(state[2]) - sin(state[1])*cos(state[0])*cos(state[2]))*cos(dt*state[7]) - dt*(sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[7])*sin(dt*state[8]) - dt*sin(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_2561591818457753953[44] = (dt*(sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*cos(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*sin(state[2])*cos(dt*state[7])*cos(state[1]))*(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + (dt*(sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*cos(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*cos(dt*state[7])*cos(state[1])*cos(state[2]))*((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_2561591818457753953[45] = 0;
   out_2561591818457753953[46] = 0;
   out_2561591818457753953[47] = 0;
   out_2561591818457753953[48] = 0;
   out_2561591818457753953[49] = 0;
   out_2561591818457753953[50] = 0;
   out_2561591818457753953[51] = 0;
   out_2561591818457753953[52] = 0;
   out_2561591818457753953[53] = 0;
   out_2561591818457753953[54] = 0;
   out_2561591818457753953[55] = 0;
   out_2561591818457753953[56] = 0;
   out_2561591818457753953[57] = 1;
   out_2561591818457753953[58] = 0;
   out_2561591818457753953[59] = 0;
   out_2561591818457753953[60] = 0;
   out_2561591818457753953[61] = 0;
   out_2561591818457753953[62] = 0;
   out_2561591818457753953[63] = 0;
   out_2561591818457753953[64] = 0;
   out_2561591818457753953[65] = 0;
   out_2561591818457753953[66] = dt;
   out_2561591818457753953[67] = 0;
   out_2561591818457753953[68] = 0;
   out_2561591818457753953[69] = 0;
   out_2561591818457753953[70] = 0;
   out_2561591818457753953[71] = 0;
   out_2561591818457753953[72] = 0;
   out_2561591818457753953[73] = 0;
   out_2561591818457753953[74] = 0;
   out_2561591818457753953[75] = 0;
   out_2561591818457753953[76] = 1;
   out_2561591818457753953[77] = 0;
   out_2561591818457753953[78] = 0;
   out_2561591818457753953[79] = 0;
   out_2561591818457753953[80] = 0;
   out_2561591818457753953[81] = 0;
   out_2561591818457753953[82] = 0;
   out_2561591818457753953[83] = 0;
   out_2561591818457753953[84] = 0;
   out_2561591818457753953[85] = dt;
   out_2561591818457753953[86] = 0;
   out_2561591818457753953[87] = 0;
   out_2561591818457753953[88] = 0;
   out_2561591818457753953[89] = 0;
   out_2561591818457753953[90] = 0;
   out_2561591818457753953[91] = 0;
   out_2561591818457753953[92] = 0;
   out_2561591818457753953[93] = 0;
   out_2561591818457753953[94] = 0;
   out_2561591818457753953[95] = 1;
   out_2561591818457753953[96] = 0;
   out_2561591818457753953[97] = 0;
   out_2561591818457753953[98] = 0;
   out_2561591818457753953[99] = 0;
   out_2561591818457753953[100] = 0;
   out_2561591818457753953[101] = 0;
   out_2561591818457753953[102] = 0;
   out_2561591818457753953[103] = 0;
   out_2561591818457753953[104] = dt;
   out_2561591818457753953[105] = 0;
   out_2561591818457753953[106] = 0;
   out_2561591818457753953[107] = 0;
   out_2561591818457753953[108] = 0;
   out_2561591818457753953[109] = 0;
   out_2561591818457753953[110] = 0;
   out_2561591818457753953[111] = 0;
   out_2561591818457753953[112] = 0;
   out_2561591818457753953[113] = 0;
   out_2561591818457753953[114] = 1;
   out_2561591818457753953[115] = 0;
   out_2561591818457753953[116] = 0;
   out_2561591818457753953[117] = 0;
   out_2561591818457753953[118] = 0;
   out_2561591818457753953[119] = 0;
   out_2561591818457753953[120] = 0;
   out_2561591818457753953[121] = 0;
   out_2561591818457753953[122] = 0;
   out_2561591818457753953[123] = 0;
   out_2561591818457753953[124] = 0;
   out_2561591818457753953[125] = 0;
   out_2561591818457753953[126] = 0;
   out_2561591818457753953[127] = 0;
   out_2561591818457753953[128] = 0;
   out_2561591818457753953[129] = 0;
   out_2561591818457753953[130] = 0;
   out_2561591818457753953[131] = 0;
   out_2561591818457753953[132] = 0;
   out_2561591818457753953[133] = 1;
   out_2561591818457753953[134] = 0;
   out_2561591818457753953[135] = 0;
   out_2561591818457753953[136] = 0;
   out_2561591818457753953[137] = 0;
   out_2561591818457753953[138] = 0;
   out_2561591818457753953[139] = 0;
   out_2561591818457753953[140] = 0;
   out_2561591818457753953[141] = 0;
   out_2561591818457753953[142] = 0;
   out_2561591818457753953[143] = 0;
   out_2561591818457753953[144] = 0;
   out_2561591818457753953[145] = 0;
   out_2561591818457753953[146] = 0;
   out_2561591818457753953[147] = 0;
   out_2561591818457753953[148] = 0;
   out_2561591818457753953[149] = 0;
   out_2561591818457753953[150] = 0;
   out_2561591818457753953[151] = 0;
   out_2561591818457753953[152] = 1;
   out_2561591818457753953[153] = 0;
   out_2561591818457753953[154] = 0;
   out_2561591818457753953[155] = 0;
   out_2561591818457753953[156] = 0;
   out_2561591818457753953[157] = 0;
   out_2561591818457753953[158] = 0;
   out_2561591818457753953[159] = 0;
   out_2561591818457753953[160] = 0;
   out_2561591818457753953[161] = 0;
   out_2561591818457753953[162] = 0;
   out_2561591818457753953[163] = 0;
   out_2561591818457753953[164] = 0;
   out_2561591818457753953[165] = 0;
   out_2561591818457753953[166] = 0;
   out_2561591818457753953[167] = 0;
   out_2561591818457753953[168] = 0;
   out_2561591818457753953[169] = 0;
   out_2561591818457753953[170] = 0;
   out_2561591818457753953[171] = 1;
   out_2561591818457753953[172] = 0;
   out_2561591818457753953[173] = 0;
   out_2561591818457753953[174] = 0;
   out_2561591818457753953[175] = 0;
   out_2561591818457753953[176] = 0;
   out_2561591818457753953[177] = 0;
   out_2561591818457753953[178] = 0;
   out_2561591818457753953[179] = 0;
   out_2561591818457753953[180] = 0;
   out_2561591818457753953[181] = 0;
   out_2561591818457753953[182] = 0;
   out_2561591818457753953[183] = 0;
   out_2561591818457753953[184] = 0;
   out_2561591818457753953[185] = 0;
   out_2561591818457753953[186] = 0;
   out_2561591818457753953[187] = 0;
   out_2561591818457753953[188] = 0;
   out_2561591818457753953[189] = 0;
   out_2561591818457753953[190] = 1;
   out_2561591818457753953[191] = 0;
   out_2561591818457753953[192] = 0;
   out_2561591818457753953[193] = 0;
   out_2561591818457753953[194] = 0;
   out_2561591818457753953[195] = 0;
   out_2561591818457753953[196] = 0;
   out_2561591818457753953[197] = 0;
   out_2561591818457753953[198] = 0;
   out_2561591818457753953[199] = 0;
   out_2561591818457753953[200] = 0;
   out_2561591818457753953[201] = 0;
   out_2561591818457753953[202] = 0;
   out_2561591818457753953[203] = 0;
   out_2561591818457753953[204] = 0;
   out_2561591818457753953[205] = 0;
   out_2561591818457753953[206] = 0;
   out_2561591818457753953[207] = 0;
   out_2561591818457753953[208] = 0;
   out_2561591818457753953[209] = 1;
   out_2561591818457753953[210] = 0;
   out_2561591818457753953[211] = 0;
   out_2561591818457753953[212] = 0;
   out_2561591818457753953[213] = 0;
   out_2561591818457753953[214] = 0;
   out_2561591818457753953[215] = 0;
   out_2561591818457753953[216] = 0;
   out_2561591818457753953[217] = 0;
   out_2561591818457753953[218] = 0;
   out_2561591818457753953[219] = 0;
   out_2561591818457753953[220] = 0;
   out_2561591818457753953[221] = 0;
   out_2561591818457753953[222] = 0;
   out_2561591818457753953[223] = 0;
   out_2561591818457753953[224] = 0;
   out_2561591818457753953[225] = 0;
   out_2561591818457753953[226] = 0;
   out_2561591818457753953[227] = 0;
   out_2561591818457753953[228] = 1;
   out_2561591818457753953[229] = 0;
   out_2561591818457753953[230] = 0;
   out_2561591818457753953[231] = 0;
   out_2561591818457753953[232] = 0;
   out_2561591818457753953[233] = 0;
   out_2561591818457753953[234] = 0;
   out_2561591818457753953[235] = 0;
   out_2561591818457753953[236] = 0;
   out_2561591818457753953[237] = 0;
   out_2561591818457753953[238] = 0;
   out_2561591818457753953[239] = 0;
   out_2561591818457753953[240] = 0;
   out_2561591818457753953[241] = 0;
   out_2561591818457753953[242] = 0;
   out_2561591818457753953[243] = 0;
   out_2561591818457753953[244] = 0;
   out_2561591818457753953[245] = 0;
   out_2561591818457753953[246] = 0;
   out_2561591818457753953[247] = 1;
   out_2561591818457753953[248] = 0;
   out_2561591818457753953[249] = 0;
   out_2561591818457753953[250] = 0;
   out_2561591818457753953[251] = 0;
   out_2561591818457753953[252] = 0;
   out_2561591818457753953[253] = 0;
   out_2561591818457753953[254] = 0;
   out_2561591818457753953[255] = 0;
   out_2561591818457753953[256] = 0;
   out_2561591818457753953[257] = 0;
   out_2561591818457753953[258] = 0;
   out_2561591818457753953[259] = 0;
   out_2561591818457753953[260] = 0;
   out_2561591818457753953[261] = 0;
   out_2561591818457753953[262] = 0;
   out_2561591818457753953[263] = 0;
   out_2561591818457753953[264] = 0;
   out_2561591818457753953[265] = 0;
   out_2561591818457753953[266] = 1;
   out_2561591818457753953[267] = 0;
   out_2561591818457753953[268] = 0;
   out_2561591818457753953[269] = 0;
   out_2561591818457753953[270] = 0;
   out_2561591818457753953[271] = 0;
   out_2561591818457753953[272] = 0;
   out_2561591818457753953[273] = 0;
   out_2561591818457753953[274] = 0;
   out_2561591818457753953[275] = 0;
   out_2561591818457753953[276] = 0;
   out_2561591818457753953[277] = 0;
   out_2561591818457753953[278] = 0;
   out_2561591818457753953[279] = 0;
   out_2561591818457753953[280] = 0;
   out_2561591818457753953[281] = 0;
   out_2561591818457753953[282] = 0;
   out_2561591818457753953[283] = 0;
   out_2561591818457753953[284] = 0;
   out_2561591818457753953[285] = 1;
   out_2561591818457753953[286] = 0;
   out_2561591818457753953[287] = 0;
   out_2561591818457753953[288] = 0;
   out_2561591818457753953[289] = 0;
   out_2561591818457753953[290] = 0;
   out_2561591818457753953[291] = 0;
   out_2561591818457753953[292] = 0;
   out_2561591818457753953[293] = 0;
   out_2561591818457753953[294] = 0;
   out_2561591818457753953[295] = 0;
   out_2561591818457753953[296] = 0;
   out_2561591818457753953[297] = 0;
   out_2561591818457753953[298] = 0;
   out_2561591818457753953[299] = 0;
   out_2561591818457753953[300] = 0;
   out_2561591818457753953[301] = 0;
   out_2561591818457753953[302] = 0;
   out_2561591818457753953[303] = 0;
   out_2561591818457753953[304] = 1;
   out_2561591818457753953[305] = 0;
   out_2561591818457753953[306] = 0;
   out_2561591818457753953[307] = 0;
   out_2561591818457753953[308] = 0;
   out_2561591818457753953[309] = 0;
   out_2561591818457753953[310] = 0;
   out_2561591818457753953[311] = 0;
   out_2561591818457753953[312] = 0;
   out_2561591818457753953[313] = 0;
   out_2561591818457753953[314] = 0;
   out_2561591818457753953[315] = 0;
   out_2561591818457753953[316] = 0;
   out_2561591818457753953[317] = 0;
   out_2561591818457753953[318] = 0;
   out_2561591818457753953[319] = 0;
   out_2561591818457753953[320] = 0;
   out_2561591818457753953[321] = 0;
   out_2561591818457753953[322] = 0;
   out_2561591818457753953[323] = 1;
}
void h_4(double *state, double *unused, double *out_5153812126293465883) {
   out_5153812126293465883[0] = state[6] + state[9];
   out_5153812126293465883[1] = state[7] + state[10];
   out_5153812126293465883[2] = state[8] + state[11];
}
void H_4(double *state, double *unused, double *out_7932675678417247005) {
   out_7932675678417247005[0] = 0;
   out_7932675678417247005[1] = 0;
   out_7932675678417247005[2] = 0;
   out_7932675678417247005[3] = 0;
   out_7932675678417247005[4] = 0;
   out_7932675678417247005[5] = 0;
   out_7932675678417247005[6] = 1;
   out_7932675678417247005[7] = 0;
   out_7932675678417247005[8] = 0;
   out_7932675678417247005[9] = 1;
   out_7932675678417247005[10] = 0;
   out_7932675678417247005[11] = 0;
   out_7932675678417247005[12] = 0;
   out_7932675678417247005[13] = 0;
   out_7932675678417247005[14] = 0;
   out_7932675678417247005[15] = 0;
   out_7932675678417247005[16] = 0;
   out_7932675678417247005[17] = 0;
   out_7932675678417247005[18] = 0;
   out_7932675678417247005[19] = 0;
   out_7932675678417247005[20] = 0;
   out_7932675678417247005[21] = 0;
   out_7932675678417247005[22] = 0;
   out_7932675678417247005[23] = 0;
   out_7932675678417247005[24] = 0;
   out_7932675678417247005[25] = 1;
   out_7932675678417247005[26] = 0;
   out_7932675678417247005[27] = 0;
   out_7932675678417247005[28] = 1;
   out_7932675678417247005[29] = 0;
   out_7932675678417247005[30] = 0;
   out_7932675678417247005[31] = 0;
   out_7932675678417247005[32] = 0;
   out_7932675678417247005[33] = 0;
   out_7932675678417247005[34] = 0;
   out_7932675678417247005[35] = 0;
   out_7932675678417247005[36] = 0;
   out_7932675678417247005[37] = 0;
   out_7932675678417247005[38] = 0;
   out_7932675678417247005[39] = 0;
   out_7932675678417247005[40] = 0;
   out_7932675678417247005[41] = 0;
   out_7932675678417247005[42] = 0;
   out_7932675678417247005[43] = 0;
   out_7932675678417247005[44] = 1;
   out_7932675678417247005[45] = 0;
   out_7932675678417247005[46] = 0;
   out_7932675678417247005[47] = 1;
   out_7932675678417247005[48] = 0;
   out_7932675678417247005[49] = 0;
   out_7932675678417247005[50] = 0;
   out_7932675678417247005[51] = 0;
   out_7932675678417247005[52] = 0;
   out_7932675678417247005[53] = 0;
}
void h_10(double *state, double *unused, double *out_6947796463662514173) {
   out_6947796463662514173[0] = 9.8100000000000005*sin(state[1]) - state[4]*state[8] + state[5]*state[7] + state[12] + state[15];
   out_6947796463662514173[1] = -9.8100000000000005*sin(state[0])*cos(state[1]) + state[3]*state[8] - state[5]*state[6] + state[13] + state[16];
   out_6947796463662514173[2] = -9.8100000000000005*cos(state[0])*cos(state[1]) - state[3]*state[7] + state[4]*state[6] + state[14] + state[17];
}
void H_10(double *state, double *unused, double *out_4560714003371089053) {
   out_4560714003371089053[0] = 0;
   out_4560714003371089053[1] = 9.8100000000000005*cos(state[1]);
   out_4560714003371089053[2] = 0;
   out_4560714003371089053[3] = 0;
   out_4560714003371089053[4] = -state[8];
   out_4560714003371089053[5] = state[7];
   out_4560714003371089053[6] = 0;
   out_4560714003371089053[7] = state[5];
   out_4560714003371089053[8] = -state[4];
   out_4560714003371089053[9] = 0;
   out_4560714003371089053[10] = 0;
   out_4560714003371089053[11] = 0;
   out_4560714003371089053[12] = 1;
   out_4560714003371089053[13] = 0;
   out_4560714003371089053[14] = 0;
   out_4560714003371089053[15] = 1;
   out_4560714003371089053[16] = 0;
   out_4560714003371089053[17] = 0;
   out_4560714003371089053[18] = -9.8100000000000005*cos(state[0])*cos(state[1]);
   out_4560714003371089053[19] = 9.8100000000000005*sin(state[0])*sin(state[1]);
   out_4560714003371089053[20] = 0;
   out_4560714003371089053[21] = state[8];
   out_4560714003371089053[22] = 0;
   out_4560714003371089053[23] = -state[6];
   out_4560714003371089053[24] = -state[5];
   out_4560714003371089053[25] = 0;
   out_4560714003371089053[26] = state[3];
   out_4560714003371089053[27] = 0;
   out_4560714003371089053[28] = 0;
   out_4560714003371089053[29] = 0;
   out_4560714003371089053[30] = 0;
   out_4560714003371089053[31] = 1;
   out_4560714003371089053[32] = 0;
   out_4560714003371089053[33] = 0;
   out_4560714003371089053[34] = 1;
   out_4560714003371089053[35] = 0;
   out_4560714003371089053[36] = 9.8100000000000005*sin(state[0])*cos(state[1]);
   out_4560714003371089053[37] = 9.8100000000000005*sin(state[1])*cos(state[0]);
   out_4560714003371089053[38] = 0;
   out_4560714003371089053[39] = -state[7];
   out_4560714003371089053[40] = state[6];
   out_4560714003371089053[41] = 0;
   out_4560714003371089053[42] = state[4];
   out_4560714003371089053[43] = -state[3];
   out_4560714003371089053[44] = 0;
   out_4560714003371089053[45] = 0;
   out_4560714003371089053[46] = 0;
   out_4560714003371089053[47] = 0;
   out_4560714003371089053[48] = 0;
   out_4560714003371089053[49] = 0;
   out_4560714003371089053[50] = 1;
   out_4560714003371089053[51] = 0;
   out_4560714003371089053[52] = 0;
   out_4560714003371089053[53] = 1;
}
void h_13(double *state, double *unused, double *out_2986484344830126898) {
   out_2986484344830126898[0] = state[3];
   out_2986484344830126898[1] = state[4];
   out_2986484344830126898[2] = state[5];
}
void H_13(double *state, double *unused, double *out_7301794569959971810) {
   out_7301794569959971810[0] = 0;
   out_7301794569959971810[1] = 0;
   out_7301794569959971810[2] = 0;
   out_7301794569959971810[3] = 1;
   out_7301794569959971810[4] = 0;
   out_7301794569959971810[5] = 0;
   out_7301794569959971810[6] = 0;
   out_7301794569959971810[7] = 0;
   out_7301794569959971810[8] = 0;
   out_7301794569959971810[9] = 0;
   out_7301794569959971810[10] = 0;
   out_7301794569959971810[11] = 0;
   out_7301794569959971810[12] = 0;
   out_7301794569959971810[13] = 0;
   out_7301794569959971810[14] = 0;
   out_7301794569959971810[15] = 0;
   out_7301794569959971810[16] = 0;
   out_7301794569959971810[17] = 0;
   out_7301794569959971810[18] = 0;
   out_7301794569959971810[19] = 0;
   out_7301794569959971810[20] = 0;
   out_7301794569959971810[21] = 0;
   out_7301794569959971810[22] = 1;
   out_7301794569959971810[23] = 0;
   out_7301794569959971810[24] = 0;
   out_7301794569959971810[25] = 0;
   out_7301794569959971810[26] = 0;
   out_7301794569959971810[27] = 0;
   out_7301794569959971810[28] = 0;
   out_7301794569959971810[29] = 0;
   out_7301794569959971810[30] = 0;
   out_7301794569959971810[31] = 0;
   out_7301794569959971810[32] = 0;
   out_7301794569959971810[33] = 0;
   out_7301794569959971810[34] = 0;
   out_7301794569959971810[35] = 0;
   out_7301794569959971810[36] = 0;
   out_7301794569959971810[37] = 0;
   out_7301794569959971810[38] = 0;
   out_7301794569959971810[39] = 0;
   out_7301794569959971810[40] = 0;
   out_7301794569959971810[41] = 1;
   out_7301794569959971810[42] = 0;
   out_7301794569959971810[43] = 0;
   out_7301794569959971810[44] = 0;
   out_7301794569959971810[45] = 0;
   out_7301794569959971810[46] = 0;
   out_7301794569959971810[47] = 0;
   out_7301794569959971810[48] = 0;
   out_7301794569959971810[49] = 0;
   out_7301794569959971810[50] = 0;
   out_7301794569959971810[51] = 0;
   out_7301794569959971810[52] = 0;
   out_7301794569959971810[53] = 0;
}
void h_14(double *state, double *unused, double *out_6840346735921613770) {
   out_6840346735921613770[0] = state[6];
   out_6840346735921613770[1] = state[7];
   out_6840346735921613770[2] = state[8];
}
void H_14(double *state, double *unused, double *out_6550827538952820082) {
   out_6550827538952820082[0] = 0;
   out_6550827538952820082[1] = 0;
   out_6550827538952820082[2] = 0;
   out_6550827538952820082[3] = 0;
   out_6550827538952820082[4] = 0;
   out_6550827538952820082[5] = 0;
   out_6550827538952820082[6] = 1;
   out_6550827538952820082[7] = 0;
   out_6550827538952820082[8] = 0;
   out_6550827538952820082[9] = 0;
   out_6550827538952820082[10] = 0;
   out_6550827538952820082[11] = 0;
   out_6550827538952820082[12] = 0;
   out_6550827538952820082[13] = 0;
   out_6550827538952820082[14] = 0;
   out_6550827538952820082[15] = 0;
   out_6550827538952820082[16] = 0;
   out_6550827538952820082[17] = 0;
   out_6550827538952820082[18] = 0;
   out_6550827538952820082[19] = 0;
   out_6550827538952820082[20] = 0;
   out_6550827538952820082[21] = 0;
   out_6550827538952820082[22] = 0;
   out_6550827538952820082[23] = 0;
   out_6550827538952820082[24] = 0;
   out_6550827538952820082[25] = 1;
   out_6550827538952820082[26] = 0;
   out_6550827538952820082[27] = 0;
   out_6550827538952820082[28] = 0;
   out_6550827538952820082[29] = 0;
   out_6550827538952820082[30] = 0;
   out_6550827538952820082[31] = 0;
   out_6550827538952820082[32] = 0;
   out_6550827538952820082[33] = 0;
   out_6550827538952820082[34] = 0;
   out_6550827538952820082[35] = 0;
   out_6550827538952820082[36] = 0;
   out_6550827538952820082[37] = 0;
   out_6550827538952820082[38] = 0;
   out_6550827538952820082[39] = 0;
   out_6550827538952820082[40] = 0;
   out_6550827538952820082[41] = 0;
   out_6550827538952820082[42] = 0;
   out_6550827538952820082[43] = 0;
   out_6550827538952820082[44] = 1;
   out_6550827538952820082[45] = 0;
   out_6550827538952820082[46] = 0;
   out_6550827538952820082[47] = 0;
   out_6550827538952820082[48] = 0;
   out_6550827538952820082[49] = 0;
   out_6550827538952820082[50] = 0;
   out_6550827538952820082[51] = 0;
   out_6550827538952820082[52] = 0;
   out_6550827538952820082[53] = 0;
}
#include <eigen3/Eigen/Dense>
#include <iostream>

typedef Eigen::Matrix<double, DIM, DIM, Eigen::RowMajor> DDM;
typedef Eigen::Matrix<double, EDIM, EDIM, Eigen::RowMajor> EEM;
typedef Eigen::Matrix<double, DIM, EDIM, Eigen::RowMajor> DEM;

void predict(double *in_x, double *in_P, double *in_Q, double dt) {
  typedef Eigen::Matrix<double, MEDIM, MEDIM, Eigen::RowMajor> RRM;

  double nx[DIM] = {0};
  double in_F[EDIM*EDIM] = {0};

  // functions from sympy
  f_fun(in_x, dt, nx);
  F_fun(in_x, dt, in_F);


  EEM F(in_F);
  EEM P(in_P);
  EEM Q(in_Q);

  RRM F_main = F.topLeftCorner(MEDIM, MEDIM);
  P.topLeftCorner(MEDIM, MEDIM) = (F_main * P.topLeftCorner(MEDIM, MEDIM)) * F_main.transpose();
  P.topRightCorner(MEDIM, EDIM - MEDIM) = F_main * P.topRightCorner(MEDIM, EDIM - MEDIM);
  P.bottomLeftCorner(EDIM - MEDIM, MEDIM) = P.bottomLeftCorner(EDIM - MEDIM, MEDIM) * F_main.transpose();

  P = P + dt*Q;

  // copy out state
  memcpy(in_x, nx, DIM * sizeof(double));
  memcpy(in_P, P.data(), EDIM * EDIM * sizeof(double));
}

// note: extra_args dim only correct when null space projecting
// otherwise 1
template <int ZDIM, int EADIM, bool MAHA_TEST>
void update(double *in_x, double *in_P, Hfun h_fun, Hfun H_fun, Hfun Hea_fun, double *in_z, double *in_R, double *in_ea, double MAHA_THRESHOLD) {
  typedef Eigen::Matrix<double, ZDIM, ZDIM, Eigen::RowMajor> ZZM;
  typedef Eigen::Matrix<double, ZDIM, DIM, Eigen::RowMajor> ZDM;
  typedef Eigen::Matrix<double, Eigen::Dynamic, EDIM, Eigen::RowMajor> XEM;
  //typedef Eigen::Matrix<double, EDIM, ZDIM, Eigen::RowMajor> EZM;
  typedef Eigen::Matrix<double, Eigen::Dynamic, 1> X1M;
  typedef Eigen::Matrix<double, Eigen::Dynamic, Eigen::Dynamic, Eigen::RowMajor> XXM;

  double in_hx[ZDIM] = {0};
  double in_H[ZDIM * DIM] = {0};
  double in_H_mod[EDIM * DIM] = {0};
  double delta_x[EDIM] = {0};
  double x_new[DIM] = {0};


  // state x, P
  Eigen::Matrix<double, ZDIM, 1> z(in_z);
  EEM P(in_P);
  ZZM pre_R(in_R);

  // functions from sympy
  h_fun(in_x, in_ea, in_hx);
  H_fun(in_x, in_ea, in_H);
  ZDM pre_H(in_H);

  // get y (y = z - hx)
  Eigen::Matrix<double, ZDIM, 1> pre_y(in_hx); pre_y = z - pre_y;
  X1M y; XXM H; XXM R;
  if (Hea_fun){
    typedef Eigen::Matrix<double, ZDIM, EADIM, Eigen::RowMajor> ZAM;
    double in_Hea[ZDIM * EADIM] = {0};
    Hea_fun(in_x, in_ea, in_Hea);
    ZAM Hea(in_Hea);
    XXM A = Hea.transpose().fullPivLu().kernel();


    y = A.transpose() * pre_y;
    H = A.transpose() * pre_H;
    R = A.transpose() * pre_R * A;
  } else {
    y = pre_y;
    H = pre_H;
    R = pre_R;
  }
  // get modified H
  H_mod_fun(in_x, in_H_mod);
  DEM H_mod(in_H_mod);
  XEM H_err = H * H_mod;

  // Do mahalobis distance test
  if (MAHA_TEST){
    XXM a = (H_err * P * H_err.transpose() + R).inverse();
    double maha_dist = y.transpose() * a * y;
    if (maha_dist > MAHA_THRESHOLD){
      R = 1.0e16 * R;
    }
  }

  // Outlier resilient weighting
  double weight = 1;//(1.5)/(1 + y.squaredNorm()/R.sum());

  // kalman gains and I_KH
  XXM S = ((H_err * P) * H_err.transpose()) + R/weight;
  XEM KT = S.fullPivLu().solve(H_err * P.transpose());
  //EZM K = KT.transpose(); TODO: WHY DOES THIS NOT COMPILE?
  //EZM K = S.fullPivLu().solve(H_err * P.transpose()).transpose();
  //std::cout << "Here is the matrix rot:\n" << K << std::endl;
  EEM I_KH = Eigen::Matrix<double, EDIM, EDIM>::Identity() - (KT.transpose() * H_err);

  // update state by injecting dx
  Eigen::Matrix<double, EDIM, 1> dx(delta_x);
  dx  = (KT.transpose() * y);
  memcpy(delta_x, dx.data(), EDIM * sizeof(double));
  err_fun(in_x, delta_x, x_new);
  Eigen::Matrix<double, DIM, 1> x(x_new);

  // update cov
  P = ((I_KH * P) * I_KH.transpose()) + ((KT.transpose() * R) * KT);

  // copy out state
  memcpy(in_x, x.data(), DIM * sizeof(double));
  memcpy(in_P, P.data(), EDIM * EDIM * sizeof(double));
  memcpy(in_z, y.data(), y.rows() * sizeof(double));
}




}
extern "C" {

void pose_update_4(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_4, H_4, NULL, in_z, in_R, in_ea, MAHA_THRESH_4);
}
void pose_update_10(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_10, H_10, NULL, in_z, in_R, in_ea, MAHA_THRESH_10);
}
void pose_update_13(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_13, H_13, NULL, in_z, in_R, in_ea, MAHA_THRESH_13);
}
void pose_update_14(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_14, H_14, NULL, in_z, in_R, in_ea, MAHA_THRESH_14);
}
void pose_err_fun(double *nom_x, double *delta_x, double *out_8557093784776090066) {
  err_fun(nom_x, delta_x, out_8557093784776090066);
}
void pose_inv_err_fun(double *nom_x, double *true_x, double *out_616659999730462983) {
  inv_err_fun(nom_x, true_x, out_616659999730462983);
}
void pose_H_mod_fun(double *state, double *out_7239846316501355358) {
  H_mod_fun(state, out_7239846316501355358);
}
void pose_f_fun(double *state, double dt, double *out_6021906953378961884) {
  f_fun(state,  dt, out_6021906953378961884);
}
void pose_F_fun(double *state, double dt, double *out_2561591818457753953) {
  F_fun(state,  dt, out_2561591818457753953);
}
void pose_h_4(double *state, double *unused, double *out_5153812126293465883) {
  h_4(state, unused, out_5153812126293465883);
}
void pose_H_4(double *state, double *unused, double *out_7932675678417247005) {
  H_4(state, unused, out_7932675678417247005);
}
void pose_h_10(double *state, double *unused, double *out_6947796463662514173) {
  h_10(state, unused, out_6947796463662514173);
}
void pose_H_10(double *state, double *unused, double *out_4560714003371089053) {
  H_10(state, unused, out_4560714003371089053);
}
void pose_h_13(double *state, double *unused, double *out_2986484344830126898) {
  h_13(state, unused, out_2986484344830126898);
}
void pose_H_13(double *state, double *unused, double *out_7301794569959971810) {
  H_13(state, unused, out_7301794569959971810);
}
void pose_h_14(double *state, double *unused, double *out_6840346735921613770) {
  h_14(state, unused, out_6840346735921613770);
}
void pose_H_14(double *state, double *unused, double *out_6550827538952820082) {
  H_14(state, unused, out_6550827538952820082);
}
void pose_predict(double *in_x, double *in_P, double *in_Q, double dt) {
  predict(in_x, in_P, in_Q, dt);
}
}

const EKF pose = {
  .name = "pose",
  .kinds = { 4, 10, 13, 14 },
  .feature_kinds = {  },
  .f_fun = pose_f_fun,
  .F_fun = pose_F_fun,
  .err_fun = pose_err_fun,
  .inv_err_fun = pose_inv_err_fun,
  .H_mod_fun = pose_H_mod_fun,
  .predict = pose_predict,
  .hs = {
    { 4, pose_h_4 },
    { 10, pose_h_10 },
    { 13, pose_h_13 },
    { 14, pose_h_14 },
  },
  .Hs = {
    { 4, pose_H_4 },
    { 10, pose_H_10 },
    { 13, pose_H_13 },
    { 14, pose_H_14 },
  },
  .updates = {
    { 4, pose_update_4 },
    { 10, pose_update_10 },
    { 13, pose_update_13 },
    { 14, pose_update_14 },
  },
  .Hes = {
  },
  .sets = {
  },
  .extra_routines = {
  },
};

ekf_lib_init(pose)
