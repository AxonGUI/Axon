/**
 * 宿主环境（`AxonEnv`）的数据形态。
 *
 * 旧做法：每个传输自己造一个「带方法」的对象写进 `AxonChannels.AxonEnv`
 * （Qt 是真实 QObject，pywebview 是手搓的同形空壳）。新做法：传输只声明
 * 数据，由 `createHostEnv` 统一物化成前端读得懂的对象——能力是数据，不是
 * 接口形状。宿主新增时只需要给出这份数据。
 */
export interface HostEnvData {
    /** 窗口名（多窗口下每个页面一份）。 */
    web_name: string;
    /** 宿主标识：qt / pywebview / tauri / qt-cpp。 */
    host?: string;
    /** 桥接协议版本；0 表示老后端（没有这个能力）。 */
    protocol_version?: number;
    /** 能力表（见 design/language-matrix.md §4）。 */
    caps?: string[];
    /** 后端会解压前端发来的压缩块。 */
    supports_codec?: boolean;
    /** 后端会把返回值也压缩。 */
    supports_codec_ret?: boolean;
}
export declare function createHostEnv(data: HostEnvData, send?: (prop: string, args: unknown[]) => void): Record<string, unknown>;
