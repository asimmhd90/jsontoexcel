import ExcelJS from 'exceljs';

export interface PipelineContext {
  inputSource: string;
  rawJson?: any[];
  flattenedData?: Record<string, any>[];
  workbook?: ExcelJS.Workbook | ExcelJS.stream.xlsx.WorkbookWriter;
  buffer?: Buffer;
  outputPath?: string;
  writeToBuffer?: boolean;
}

export interface Step {
  execute(context: PipelineContext): Promise<PipelineContext>;
}
