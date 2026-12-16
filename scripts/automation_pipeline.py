"""Supply chain automation pipeline: raw CSV -> clean -> SQLite -> SQL analysis -> report.

Run from any folder:
    python scripts/automation_pipeline.py
"""

import os
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine

# file paths, relative to the project root so the script runs from any folder
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DATA = os.path.join(PROJECT_ROOT, 'data', 'DataCoSupplyChainDataset.csv')
CLEANED_DATA = os.path.join(PROJECT_ROOT, 'data', 'cleaned_supply_chain.csv')
DATABASE = os.path.join(PROJECT_ROOT, 'data', 'cleaned_supply_chain.db')
QUERIES = os.path.join(PROJECT_ROOT, 'sql', 'queries.sql')
REPORT = os.path.join(PROJECT_ROOT, 'data', 'summary_report.txt')

# columns that are not needed, or are sensitive (customer passwords and emails)
DROP_COLUMNS = ['Product Description', 'Order Zipcode', 'Customer Password', 'Customer Email']
DATE_COLUMNS = ['order date (DateOrders)', 'shipping date (DateOrders)']

# names for the queries in sql/queries.sql, in the order they appear there
QUERY_NAMES = [
    'Delivery Delay Rate by Shipping Mode',
    'Revenue by Market',
    'Top 5 Most Profitable Categories',
    'Monthly Order Trends',
]


# function for cleaning and validating the dataset
def clean_data(filepath):
    print("Loading data ...")
    df = pd.read_csv(filepath, encoding='latin-1')
    quality = {'Rows loaded': len(df)}

    # drop unused and sensitive columns
    df = df.drop(columns=DROP_COLUMNS, errors='ignore')

    # remove exact duplicate rows (each row should be one unique order line)
    duplicates = int(df.duplicated().sum())
    df = df.drop_duplicates()
    quality['Duplicate rows removed'] = duplicates

    # handle missing values in the customer fields
    quality['Missing customer last names filled'] = int(df['Customer Lname'].isna().sum())
    quality['Missing customer ZIP codes filled'] = int(df['Customer Zipcode'].isna().sum())
    df['Customer Lname'] = df['Customer Lname'].fillna("Unknown")
    df['Customer Zipcode'] = df['Customer Zipcode'].fillna(0)

    # convert order and shipping dates to datetime, and count any that fail
    for col in DATE_COLUMNS:
        df[col] = pd.to_datetime(df[col], errors='coerce')
        failed = int(df[col].isna().sum())
        quality[f'Unreadable dates in "{col}"'] = failed
        if failed:
            print(f"Warning: {failed} values in '{col}' could not be read as dates")

    # any other missing values left, so nothing goes unnoticed
    remaining = df.isna().sum()
    quality['Columns with missing values left'] = (
        ', '.join(f"{col} ({n})" for col, n in remaining[remaining > 0].items()) or 'none'
    )

    # sanity checks on the values the analysis depends on
    quality['Orders'] = int(df['Order Id'].nunique())
    quality['Rows with negative quantity'] = int((df['Order Item Quantity'] < 0).sum())
    quality['Rows with negative sales'] = int((df['Sales'] < 0).sum())
    quality['Rows shipped before ordered'] = int(
        (df['shipping date (DateOrders)'] < df['order date (DateOrders)']).sum()
    )
    quality['Rows after cleaning'] = len(df)

    # save the cleaned dataset to a new csv file
    df.to_csv(CLEANED_DATA, index=False)
    print(f"Saved cleaned data to {CLEANED_DATA}!")
    return df, quality


# function for loading the cleaned dataset into the database
def load_to_database(df):
    print("Connecting to database ...")
    engine = create_engine(f'sqlite:///{DATABASE}')
    print("Database connected successfully!")

    # load the cleaned dataset into a new table in the database
    df.to_sql('cleaned_supply_chain', con=engine, if_exists='replace', index=False)

    # check that every row made it into the database
    loaded = pd.read_sql_query('SELECT count(*) AS n FROM cleaned_supply_chain', con=engine)['n'][0]
    if loaded != len(df):
        raise ValueError(f"Expected {len(df)} rows in the database but found {loaded}")
    print(f"Data loaded into database successfully! ({loaded:,} rows)")
    return engine


# read the analysis queries from sql/queries.sql, so the SQL lives in one place
def read_queries(filepath):
    with open(filepath, encoding='utf-8') as f:
        text = f.read()
    queries = []
    for statement in text.split(';'):
        # drop comment lines and keep only statements with SQL in them
        lines = [line for line in statement.splitlines() if not line.strip().startswith('--')]
        sql = '\n'.join(lines).strip()
        if sql:
            queries.append(sql)
    if len(queries) != len(QUERY_NAMES):
        raise ValueError(f"Expected {len(QUERY_NAMES)} queries in {filepath}, found {len(queries)}")
    return dict(zip(QUERY_NAMES, queries))


# analysis function
def run_analysis(engine):
    print("Running analysis ...")
    results = {
        name: pd.read_sql_query(sql, con=engine)
        for name, sql in read_queries(QUERIES).items()
    }
    print("Analysis completed successfully!")
    return results


# function to generate summary report
def generate_report(results, quality):
    print("Generating summary report ...")
    # create a timestamp for the report
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    divider = "\n\n" + "=" * 50 + "\n\n"

    # write the data quality checks and the query results to a text file
    with open(REPORT, 'w') as f:
        f.write(f"SUPPLY CHAIN SUMMARY REPORT\nGenerated on {timestamp}\n")
        f.write("=" * 50 + "\n\n")

        f.write("Data Quality Checks:\n")
        for check, value in quality.items():
            f.write(f"  {check}: {value:,}\n" if isinstance(value, int) else f"  {check}: {value}\n")

        for number, (name, table) in enumerate(results.items(), start=1):
            f.write(divider)
            f.write(f"{number}. {name}:\n")
            f.write(table.to_string(index=False))

    print(f"Summary report saved to {REPORT}!")


# main function to run the entire pipeline
def main():
    print("\n" + "=" * 60)
    print("SUPPLY CHAIN ANALYSIS PIPELINE STARTING ...")
    print("=" * 60)

    # check if the file exists before running the pipeline
    if not os.path.exists(RAW_DATA):
        print(f"Error: Raw data file '{RAW_DATA}' not found. Please check the file path and try again.")
        return

    df, quality = clean_data(RAW_DATA)  # clean and validate the dataset
    engine = load_to_database(df)  # load the cleaned dataset into the database
    results = run_analysis(engine)  # run the analysis queries from sql/queries.sql
    generate_report(results, quality)  # generate the summary report

    print("\n" + "=" * 60)
    print("SUPPLY CHAIN ANALYSIS PIPELINE COMPLETED SUCCESSFULLY!")
    print("=" * 60)


if __name__ == "__main__":
    main()
