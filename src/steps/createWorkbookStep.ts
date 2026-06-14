import { PipelineContext, Step } from '../types';
import ExcelJS from 'exceljs';

export class CreateWorkbookStep implements Step {
  async execute(context: PipelineContext): Promise<PipelineContext> {
    if (!context.flattenedData || context.flattenedData.length === 0) {
      throw new Error('CreateWorkbookStep requires non-empty flattenedData in the context.');
    }

    let workbook: ExcelJS.Workbook | ExcelJS.stream.xlsx.WorkbookWriter;
    let worksheet: ExcelJS.Worksheet;

    const isS3 = context.outputPath && context.outputPath.startsWith('s3://');

    if (context.writeToBuffer || !context.outputPath || isS3) {
      workbook = new ExcelJS.Workbook();
      workbook.creator = 'JSON to Excel Utility';
      workbook.created = new Date();
      worksheet = workbook.addWorksheet('Data');
    } else {
      workbook = new ExcelJS.stream.xlsx.WorkbookWriter({
        filename: context.outputPath,
        useStyles: true,
        useSharedStrings: true
      });
      worksheet = workbook.addWorksheet('Data');
    }

    // Extract all unique keys across all objects to create columns
    const allKeys = new Set<string>();
    for (const item of context.flattenedData) {
      for (const key of Object.keys(item)) {
        allKeys.add(key);
      }
    }

    const columns: Partial<ExcelJS.Column>[] = Array.from(allKeys).map((key) => ({
      header: key,
      key: key,
      width: Math.max(key.length + 5, 15), // Basic width estimation
    }));

    worksheet.columns = columns;

    // Helper to sanitize fields to prevent Excel Formula Injection (CSV Injection)
    const sanitizeValue = (val: any) => {
      if (typeof val === 'string') {
        const trimmed = val.trim();
        if (/^[=+\-@]/.test(trimmed)) {
          return `'${val}`;
        }
      }
      return val;
    };

    // Add rows and commit
    context.flattenedData.forEach((item) => {
      const sanitizedItem: any = {};
      for (const [k, v] of Object.entries(item)) {
        sanitizedItem[k] = sanitizeValue(v);
      }

      if ('commit' in workbook) {
        worksheet.addRow(sanitizedItem).commit();
      } else {
        worksheet.addRow(sanitizedItem);
      }
    });

    if ('commit' in workbook) {
      worksheet.commit();
    } else {
      worksheet.getRow(1).font = { bold: true };
    }

    return {
      ...context,
      workbook,
    };
  }
}
