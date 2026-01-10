import streamlit as st
import datetime
import pandas as pd
import plotly.express as px
import ast
import requests
from io import BytesIO


#%%
##Formatting
#format Page
st.set_page_config(layout="wide",initial_sidebar_state="expanded")
#Formatting for Markdown
st.title("MLB Games This Season")
st.markdown("This is a dahsboard to map out the homes games within the *2024 MLB baseball season.* You can sort by team, state and date to find the ideal game based on geography.")






#%%
#Check if data is avaialble 
# #if not Get the Data
#modify data as needed
try:
    CSV = '1aPOm3oFMmz0nUgGhBVGEwucAKIdokC-p'
    csv_url = f'https://drive.google.com/uc?export=download&id={CSV}'
    file = requests.get(csv_url)
    bytesio = BytesIO(file.content)
    games = pd.read_csv(bytesio)
except:
    st.text("DATA ERROR")
    

#DATA_URL="https://github.com/Emery-Dittmer/Streamlit-Apps/blob/main/MLB/MLB%20Games.xlsx"
#mlb_data = requests.get(DATA_URL)
#st.write(mlb_data.content)

try:
    games=games.drop(columns=['Unnamed: 0'])
except:
    games=games
    
#st.dataframe(games)
    
games['Full Date']=games['Date']
games['Date'] = pd.to_datetime(games['Date'], format='%A, %B %d, %Y')
cols = games.columns.tolist()
cols = cols[-1:] + cols[:-1]
games = games[cols]

# Create a new DataFrame to store cumulative counts
cumulative_counts_df = pd.DataFrame(columns=['Date', 'Home Team', 'Cumulative Games'])

# Iterate over unique teams
for team in games['Home Team'].unique():
    team_df = games[games['Home Team'] == team].sort_values('Date')
    team_df['Cumulative Games'] = range(1, len(team_df) + 1)
    cumulative_counts_df = pd.concat([cumulative_counts_df, team_df])


team = games['Home Team'].drop_duplicates()
available_years = sorted(games['Date'].dt.year.unique().tolist())

#%%
#functions

def datafilter(df):
    #Season
    df = df[df['Date'].dt.year == st.session_state.selected_year]
    #Team filter (respect Home/Away selection)
    if team:
        selected_locations = st.session_state.pivot_location
        if selected_locations:
            mask = False
            if "Home" in selected_locations:
                mask = mask | df['Home Team'].isin(team)
            if "Away" in selected_locations:
                mask = mask | df['Away Team'].isin(team)
            df = df[mask]
        else:
            df = df[df['Home Team'].isin(team) | df['Away Team'].isin(team)]
    #Dates
    start_date = pd.to_datetime(d1)
    end_date = pd.to_datetime(d2)
    df=df[df['Date'].between(start_date, end_date)]
    #Weekday
    if weekday:
        df = df[df['Date'].dt.day_name().isin(weekday)]
    #US State
    if us_state:
        df = df[df['State'].astype(str).str.strip().isin(us_state)]
    
    #reset delta
    delta=start_date-end_date
    min_date=start_date
    return df

def increment_week():
    st.session_state.min_date= pd.to_datetime(d1)
    st.session_state.min_date+= datetime.timedelta(days=7)

def sync_season_start():
    year_dates = games[games['Date'].dt.year == st.session_state.selected_year]['Date']
    if not year_dates.empty:
        st.session_state.start_date = year_dates.min()
        st.session_state.end_date = year_dates.max()

#%%
#Session State
if 'ult_min_date' not in st.session_state:
    st.session_state.ult_min_date = games['Date'].min()

if 'min_date' not in st.session_state:
    st.session_state.min_date = games['Date'].min()
    min_date=st.session_state.min_date
    
if 'start_date' not in st.session_state:
    st.session_state.start_date = games['Date'].min()

if 'end_date' not in st.session_state:
    st.session_state.end_date = games['Date'].max()

if 'selected_year' not in st.session_state:
    st.session_state.selected_year = available_years[0]
if 'pivot_location' not in st.session_state:
    st.session_state.pivot_location = []



#%%
#Get the Sidebar with calendar
with st.sidebar:
    st.radio(
        "Season",
        available_years,
        horizontal=True,
        key="selected_year",
        on_change=sync_season_start
    )
    
    d1 = st.date_input(
        "Start Date",
        st.session_state.start_date,
        format="DD.MM.YYYY"
    )

    d2 = st.date_input(
        "End Date",
        st.session_state.end_date,
        format="DD.MM.YYYY"
    )

    st.session_state.start_date = d1
    st.session_state.end_date = d2
    
    st.markdown("Time Period <br> " +
                "**"+ d1.strftime("%A, %B %d, %Y") + "**"+
                '  <br> to <br> ' + 
                "**"+ d2.strftime("%A, %B %d, %Y") + "**",
                unsafe_allow_html=True)
    team = st.multiselect(
        'Select Team',
        (games['Home Team'].drop_duplicates().sort_values())
    )
    
    us_state=st.multiselect(
        'Select US State',
        games['State'].drop_duplicates().sort_values()
    )

    weekday = st.multiselect(
        'Select Weekday',
        ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
    )

    st.markdown("**Home/Away Filter**")
    show_home = st.checkbox("Home", value=("Home" in st.session_state.pivot_location))
    show_away = st.checkbox("Away", value=("Away" in st.session_state.pivot_location))
    st.session_state.pivot_location = []
    if show_home:
        st.session_state.pivot_location.append("Home")
    if show_away:
        st.session_state.pivot_location.append("Away")
    
    # Increment the date forward by 1 week when the button is clicked
    #st.button('Next Week', on_click=increment_week)
    #games=st.button('Reset',on_click=reset_data,type='primary')
    
games=datafilter(games)
cumulative_counts_df=datafilter(cumulative_counts_df)

#%%
#Dashboard Elements

#expander with raw data
with st.expander('Open for Raw Data'):
    st.dataframe(games)


st.subheader("Home/Away Pivot Table")
# Build a date x team pivot showing Home/Away for each team on each date.
home_rows = games[['Date', 'Home Team']].rename(columns={'Home Team': 'Team'})
home_rows['Location'] = 'Home'
away_rows = games[['Date', 'Away Team']].rename(columns={'Away Team': 'Team'})
away_rows['Location'] = 'Away'
pivot_source = pd.concat([home_rows, away_rows], ignore_index=True)
pivot_source = pivot_source.dropna(subset=['Team', 'Location'])
pivot_source = pivot_source[
    ~pivot_source['Team'].astype(str).str.strip().str.lower().eq('none')
]
pivot_source = pivot_source[
    ~pivot_source['Location'].astype(str).str.strip().str.lower().eq('none')
]
selected_locations = st.session_state.pivot_location or ["Any"]
if selected_locations != ["Any"]:
    pivot_source = pivot_source[pivot_source['Location'].isin(selected_locations)]
def _join_locations(values):
    return ", ".join(sorted(set(values)))

home_away_pivot = pivot_source.pivot_table(
        index='Date',
        columns='Team',
        values='Location',
        aggfunc=_join_locations
).sort_index()

pivot_display = home_away_pivot.reset_index()
pivot_display.insert(1, 'Weekday', pivot_display['Date'].dt.strftime('%A'))
pivot_display['Date'] = pivot_display['Date'].dt.strftime('%d-%b-%Y')
team_order = [t for t in team if t in pivot_display.columns] if team else []
state_team_order = []
if us_state:
    state_team_order = games[games['State'].astype(str).str.strip().isin(us_state)]['Home Team'].drop_duplicates().tolist()
    state_team_order = [t for t in state_team_order if t in pivot_display.columns]
ordered_teams = team_order + [t for t in state_team_order if t not in team_order]
if ordered_teams:
    remaining_teams = [c for c in pivot_display.columns if c not in ordered_teams + ['Date', 'Weekday']]
    pivot_display = pivot_display[['Date', 'Weekday'] + ordered_teams + remaining_teams]
if not pivot_display.empty:
    pivot_display = pivot_display.fillna("")
def _home_away_style(value):
    if pd.isna(value):
        return ""
    value = str(value)
    if "Home" in value and "Away" in value:
        return "background-color: #f5d76e; color: #000000;"
    if "Home" in value:
        return "background-color: #b8e986; color: #000000;"
    if "Away" in value:
        return "background-color: #7fb3ff; color: #000000;"
    return ""

if pivot_display.empty:
    st.info("No pivot data for the current filters.")
else:
    styled_pivot = pivot_display.style.applymap(
        _home_away_style,
        subset=pd.IndexSlice[:, pivot_display.columns.difference(['Date'])]
    )
    st.dataframe(styled_pivot, use_container_width=True)


#st.map(homegames,latitude='LAT',longitude='LON')

map_games = px.scatter_mapbox(games, 
                        lat = 'Home Team Lat',
                        lon = 'Home Team Long', 
                        color = 'Home Team',
                        zoom=2.5,
                        mapbox_style = 'carto-darkmatter')
st.subheader("Home Games Map")
st.plotly_chart(map_games, use_container_width=True)

tab1, tab2, tab3 = st.tabs(["Heatmap of Games","Distribution of Games", "Cumulative Games"])
with tab1:
   # Create a new DataFrame for heatmap
    heatmap_df = pd.DataFrame(columns=['Team', 'Opponent', 'Count'])

    # Iterate through each row and count occurrences of home and away teams
    for _, row in games.iterrows():
        # Home team
        heatmap_df = pd.concat([heatmap_df, pd.DataFrame({'Team': [row['Home Team']], 'Opponent': [row['Away Team']], 'Count': [1]})], ignore_index=True)
        # Away team
        heatmap_df = pd.concat([heatmap_df, pd.DataFrame({'Team': [row['Away Team']], 'Opponent': [row['Home Team']], 'Count': [1]})], ignore_index=True)

    # Group by team and opponent and sum the counts
    heatmap_df = heatmap_df.groupby(['Team', 'Opponent']).sum().reset_index()

    # Create a pivot table for the heatmap
    heatmap_pivot = heatmap_df.pivot(index='Team', columns='Opponent', values='Count').fillna(0)

    # Create heatmap using Plotly
    fig = px.imshow(heatmap_pivot.values,
                    labels=dict(color='Count'),
                    x=heatmap_pivot.columns,
                    y=heatmap_pivot.index,
                    color_continuous_scale='Viridis')

    # Customize the layout if needed
    fig.update_layout(
        title='Home vs Away Teams Heatmap',
        xaxis_title='Opponent',
        yaxis_title='Team'
    )
   
    st.plotly_chart(fig, theme="streamlit", use_container_width=True)
with tab2:
    # Use the Streamlit theme.
    # This is the default. So you can also omit the theme argument.
    fig=px.pie(games,names='Home Team')
    st.plotly_chart(fig, theme="streamlit", use_container_width=True)
with tab3:
    # Use the native Plotly theme.
    fig=px.line(cumulative_counts_df,x='Date',y='Cumulative Games',color='Home Team')
    st.plotly_chart(fig, theme="streamlit", use_container_width=True)



#st.write(d)
# %%
