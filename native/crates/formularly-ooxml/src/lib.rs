//! WordprocessingML and PresentationML writers for Formularly's own equations.
//!
//! The crate builds `.docx` documents and `.pptx` decks whose equations are
//! embedded OLE objects of class `Formularly.Equation`: a vector picture drawn
//! by Formularly sits beside a compound file holding the lossless canonical
//! payload, and Word/PowerPoint display the picture without ever opening their
//! own equation editors.

pub mod astmerge;
pub mod audit;
pub mod clipboard;
pub mod eqaccess;
pub mod eqmetrics;
pub mod guard;
pub mod zipstream;
pub mod ast;
pub mod canonical;
pub mod chem;
pub mod convert;
pub mod error;
pub mod latex;
pub mod latex_symbols;
pub mod omml;
pub mod scan;
pub mod cfb;
pub mod docx;
pub mod fixture;
pub mod numbering;
pub mod object;
pub mod odt;
pub mod opc;
pub mod pptx;
pub mod store;
pub mod xml;

pub use docx::{
    convert_in_place, convert_in_place_with_mtef, replace_equation_in_place, Block,
    ConvertedEquationInfo, DisplayEquation,
    Docx, DocxError, EquationPicture, InPlaceOptions, InPlaceReport, InPlaceResult,
    NumberedDisplay, OwnEquation, Paragraph, PictureFormat, Run,
};
pub use object::PRODUCT_VERSION;
